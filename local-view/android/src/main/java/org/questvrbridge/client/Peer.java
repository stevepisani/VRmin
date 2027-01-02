// SPDX-License-Identifier: GPL-3.0-only
package org.questvrbridge.client;

import android.content.Context;
import android.net.*;
import android.view.Surface;
import android.os.SystemClock;

import java.io.*;
import java.net.*;
import java.security.*;
import javax.net.ssl.*;

final class Peer extends Thread {
    interface UI {
        void status(Peer owner, String message);
        void video(Peer owner, int width, int height);
    }
    private final Context context;
    private final int slot;
    private final boolean single;
    private final UI ui;
    private final Surface surface;
    private final StreamDecoder decoder;
    private final boolean hdmi;
    private static final class DecoderUnavailable extends IOException {}
    private volatile Socket current;
    private volatile boolean done;

    Peer(Context c, int slot, boolean single, boolean hdmi, Surface surface, UI ui) {
        super("desk-" + slot);
        this.context = c.getApplicationContext();
        this.slot = slot;
        this.single = single;
        this.hdmi = hdmi;
        this.decoder = new StreamDecoder(!hdmi);
        this.ui = ui;
        this.surface = surface;
    }

    void cancel() {
        done = true;
        interrupt();
        Socket s = current;
        if (s != null) try { s.close(); } catch (IOException ignored) {}
    }

    private Network network(Inet4Address ip) throws IOException {
        ConnectivityManager cm = context.getSystemService(ConnectivityManager.class);
        for (Network n : cm.getAllNetworks()) {
            NetworkCapabilities caps = cm.getNetworkCapabilities(n);
            LinkProperties props = cm.getLinkProperties(n);
            if (caps == null || props == null || !caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)
                    || !caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_NOT_VPN)) continue;
            for (LinkAddress a : props.getLinkAddresses())
                if (Wire.directlyConnected(a.getAddress(), a.getPrefixLength(), ip)) return n;
        }
        throw new NoRouteToHostException();
    }

    static Config pairing(Context context, boolean single, int slot) throws IOException {
        if (!single && context.getFileStreamPath("single").exists())
            throw new IOException("Restart after pairing");
        try (InputStream input = context.openFileInput(single ? "single" : "desk" + slot)) {
            return Config.read(input, single);
        }
    }

    private void session() throws Exception {
        try (Config config = pairing(context, single, slot); Socket raw = new Socket()) {
            int index = single ? slot : 1;
            int port = config.port(index);
            if (hdmi != config.hdmi(index)) throw new IOException("Pairing changed");
            Network wifi = network(config.ip);
            current = raw;
            if (done) return;
            wifi.bindSocket(raw);
            raw.setTcpNoDelay(true);
            raw.connect(new InetSocketAddress(config.ip, port), 4000);
            if (done) return;
            try (SSLSocket tls = Session.open(raw, config.der, config.token(index))) {
                DataInputStream in = new DataInputStream(new BufferedInputStream(tls.getInputStream(), 65536));
                boolean first = true;
                long waitingSince = 0;
                while (!done) {
                    Wire.Frame frame = new Wire.Frame(in);
                    long now = SystemClock.elapsedRealtime();
                    if (waitingSince != 0 && decoder.lastRenderedMs >= waitingSince) waitingSince = 0;
                    if (frame.body != null && (!first || frame.key)) {
                        first = false;
                        if (waitingSince == 0) waitingSince = now;
                        decoder.feed(frame.body, 0, frame.body.length, frame.key, frame.width, frame.height);
                        if (!decoder.configured()) throw new DecoderUnavailable();
                    }
                    // A static window can send only keepalives. Start the watchdog on video.
                    if (waitingSince != 0 && now - waitingSince >= 5000)
                        throw new DecoderUnavailable();
                }
            }
        } finally {
            current = null;
        }
    }

    @Override public void run() {
        decoder.attach(surface, new StreamDecoder.Host() {
            public void requestKey() { /* The sender supplies periodic keyframes. No input channel. */ }
            public void onSize(int w, int h) { ui.video(Peer.this, w, h); }
        });
        try {
            while (!done) {
                String status = "Host unavailable · retrying";
                try {
                    session();
                } catch (DecoderUnavailable e) {
                    status = "Decoder busy · retrying\nPause another feed to free resources";
                } catch (FileNotFoundException e) {
                    status = single ? "Re-pair sources over USB" : "Pair Mac " + slot + " over USB";
                } catch (NoRouteToHostException e) {
                    status = "Connect to the same local Wi-Fi";
                } catch (GeneralSecurityException | SSLException e) {
                    status = "Check clock and re-pair via USB";
                } catch (Exception ignored) { /* Do not print host identifiers or credentials. */ }
                decoder.reset();
                if (done) break;
                ui.status(this, status);
                try { Thread.sleep(2200); } catch (InterruptedException e) { return; }
            }
        } finally { decoder.detach(); }
    }
}
