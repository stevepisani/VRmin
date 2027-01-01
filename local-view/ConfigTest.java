// SPDX-License-Identifier: GPL-3.0-only
package org.questvrbridge.client;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.Base64;

public final class ConfigTest {
    private static String key(int n) {
        byte[] token = new byte[32];
        token[0] = (byte)n;
        return Base64.getEncoder().encodeToString(token) + "\n";
    }

    // Certificate validity is tested in SessionTest. This fixture checks routing and file bounds.
    private static Config parse(String record, boolean single) throws IOException {
        return Config.read(new ByteArrayInputStream(record.getBytes(StandardCharsets.US_ASCII)), single);
    }

    private static void check(boolean value) {
        if (!value) throw new AssertionError();
    }

    private static void reject(String record, boolean single) throws IOException {
        try (Config ignored = parse(record, single)) { throw new AssertionError("Unexpected pairing"); }
        catch (IOException expected) {}
    }

    public static void main(String[] args) throws IOException {
        String ip = "192.168.1.28\n", cert = "AQID\n", legacy = ip + cert + key(1);
        String base = "1\n" + ip;
        String three = base + "3\n" + cert + key(1) + key(2) + key(3);
        try (Config c = parse(legacy, false)) {
            check(c.count() == 1 && c.port(1) == 47621 && c.token(1)[0] == 1);
        }
        String keys = "";
        for (int count = 1; count <= 3; count++) {
            keys += key(count);
            byte[] secret;
            try (Config c = parse(base + count + "\n" + cert + keys, true)) {
                check(c.count() == count && c.ip.getHostAddress().equals(ip.trim()));
                for (int i=1; i<=count; i++) {
                    check(c.port(i) == 47620 + i && c.token(i)[0] == i);
                }
                secret = c.token(count);
                try { c.token(count + 1); throw new AssertionError(); } catch (IOException ok) {}
                try { c.port(0); throw new AssertionError(); } catch (IOException ok) {}
            }
            check(secret[0] == 0);
        }
        for (String bad : new String[]{"", legacy, three + "\n", three + key(4),
                three.replace("192.168.1.28","8.8.8.8"), three.replace(ip,"host.local\n"),
                three.replace(key(3),key(1)), three.replace(key(2),""),
                three.replace(key(2),"Aw==\n"), three.replace(cert,"bad base64\n"),
                three.replace("3\n"+cert, "4\n"+cert)+key(4), "2"+three.substring(1),
                base + "0\n"+cert, "a".repeat(16384)}) reject(bad, true);
        reject(three, false);
        System.out.println("Single-window, three-window and legacy pairing tests passed");
    }
}
