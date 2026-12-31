// Only for the loopback fixture. The APK never includes these entry points.
// SPDX-License-Identifier: GPL-3.0-only
package org.questvrbridge.client;
import java.io.*;
import java.net.*;
import java.nio.file.*;
import java.util.concurrent.*;
import javax.net.ssl.*;

public final class SessionTest {
    static Socket connect(int port) throws IOException {
        return new Socket(InetAddress.getByAddress(new byte[] {127,0,0,1}), port);
    }
    static DataInputStream input(Socket sock) throws IOException {
        return new DataInputStream(sock.getInputStream());
    }
    static void video(int port, byte[] der, byte[] token, int slot) throws Exception {
        try (Socket raw = connect(port); SSLSocket tls = Session.open(raw, der, token)) {
            DataInputStream in = input(tls);
            WireTest.check("TLSv1.3".equals(tls.getSession().getProtocol()));
            WireTest.check(new Wire.Frame(in).body == null);
            Wire.Frame f = new Wire.Frame(in);
            WireTest.check(f.key && f.body[5] == slot);
            if (slot == 2) {
                Wire.Frame next = new Wire.Frame(in);
                WireTest.check(!next.key && next.body[5] == slot);
            }
        }
    }
    public static void main(String[] args) throws Exception {
        int p = Integer.parseInt(args[0]), q = Integer.parseInt(args[1]);
        byte[] a = Files.readAllBytes(Path.of("1.der")), b = Files.readAllBytes(Path.of("2.der"));
        byte[] x = Files.readAllBytes(Path.of("1.token")), y = Files.readAllBytes(Path.of("2.token"));
        try (Socket raw = connect(p); SSLSocket bad = Session.open(raw, b, x)) {
            throw new AssertionError("Mismatch accepted");
        } catch (SSLException expected) { /* wrong server */ }
        try (Socket raw = connect(p); SSLSocket tls = Session.open(raw, a, y)) {
            WireTest.check(input(tls).read() == -1);
        }
        ExecutorService pool = Executors.newFixedThreadPool(2);
        try {
            Future<?> one = pool.submit(() -> { video(p,a,x,1); return null; });
            Future<?> two = pool.submit(() -> { video(q,b,y,2); return null; });
            one.get(12,TimeUnit.SECONDS);
            two.get(12,TimeUnit.SECONDS);
        } finally { pool.shutdownNow(); }
        System.out.println("Two concurrent TLS sessions and cross-slot rejection passed");
    }
}
