// SPDX-License-Identifier: GPL-3.0-only
package org.questvrbridge.client;

import android.content.Context;
import android.net.*;
import android.util.Base64;
import android.view.Surface;

import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.security.*;
import java.security.cert.CertificateFactory;
import java.security.cert.X509Certificate;
import javax.net.ssl.*;

final class Peer extends Thread {
    interface UI {
        void status(Peer owner, String message);
        void video(Peer owner, int width, int height);
    }
    private final Context context;
    private final String slot;
    private final UI ui;
    private final Surface surface;
    private final StreamDecoder decoder = new StreamDecoder(true);
    private volatile Socket current;
    private volatile boolean done;

    Peer(Context c, String slot, Surface surface, UI ui) {
        super("desk-" + slot);
        this.context = c.getApplicationContext();
        this.slot = slot;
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

    private void session() throws Exception {
        Inet4Address ip;
        byte[] token, der;
        try (BufferedReader r = new BufferedReader(new InputStreamReader(
                context.openFileInput("desk" + slot), StandardCharsets.US_ASCII))) {
            ip = Wire.address(r.readLine());
            der = Base64.decode(r.readLine(), Base64.NO_WRAP);
            token = Base64.decode(r.readLine(), Base64.NO_WRAP);
            if (token.length != 32 || r.readLine() != null) throw new IOException("Invalid pairing");
        }
        X509Certificate cert = (X509Certificate)CertificateFactory.getInstance("X.509")
                .generateCertificate(new ByteArrayInputStream(der));
        cert.checkValidity();
        KeyStore pins = KeyStore.getInstance(KeyStore.getDefaultType());
        pins.load(null, null);
        pins.setCertificateEntry("desk", cert);
        TrustManagerFactory tm = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm());
        tm.init(pins);
        SSLContext ctx = SSLContext.getInstance("TLS");
        ctx.init(null, tm.getTrustManagers(), null);
        Network wifi = network(ip);
        try (Socket raw = new Socket()) {
            current = raw;
            if (done) return;
            wifi.bindSocket(raw);
            raw.setTcpNoDelay(true);
            raw.connect(new InetSocketAddress(ip, Wire.PORT), 4000);
            try (SSLSocket tls = (SSLSocket)ctx.getSocketFactory()
                    .createSocket(raw, ip.getHostAddress(), Wire.PORT, true)) {
                tls.setEnabledProtocols(new String[]{"TLSv1.3"});
                tls.setSoTimeout(6000);
                tls.startHandshake();
                if (!MessageDigest.isEqual(der, tls.getSession().getPeerCertificates()[0].getEncoded()))
                    throw new SSLPeerUnverifiedException("Unexpected Mac certificate");
                if (done) return;
                // The only application bytes this client ever sends.
                tls.getOutputStream().write(token);
                tls.getOutputStream().flush();
                DataInputStream in = new DataInputStream(new BufferedInputStream(tls.getInputStream(), 65536));
                boolean first = true;
                while (!done) {
                    Wire.Frame frame = new Wire.Frame(in);
                    if (frame.body == null) continue;
                    if (first && !frame.key) continue;
                    first = false;
                    decoder.feed(frame.body, 0, frame.body.length, frame.key, frame.width, frame.height);
                }
            }
        } finally {
            current = null;
            java.util.Arrays.fill(token, (byte)0);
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
                } catch (FileNotFoundException e) {
                    status = "Pair Mac " + slot + " over USB";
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
