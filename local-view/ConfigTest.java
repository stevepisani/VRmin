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

    private static void hostRecord() throws IOException {
        try (Config c = Config.read(System.in, true)) {
            check(c.count() == 5 && c.ip.getHostAddress().equals("192.168.1.28"));
            check(java.util.Arrays.equals(c.der, new byte[]{1, 2, 3}));
            for (int i = 1; i <= 5; i++) {
                check(c.hdmi(i) == (i == 2 || i == 4));
                check(c.port(i) == 47620 + i);
                for (byte b : c.token(i)) check(b == i);
            }
        }
        System.out.println("Five-slot Python to JVM pairing passed");
    }

    public static void main(String[] args) throws IOException {
        if (args.length == 1 && args[0].equals("--host-record")) {
            hostRecord();
            return;
        }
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
                    check(!c.hdmi(i) && c.port(i) == 47620 + i && c.token(i)[0] == i);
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
        // Exhaust every HDMI/window ordering, including illegal combinations.
        for (int n = 1; n <= Config.MAX_SOURCES; n++) {
            for (int mask = 0; mask < (1 << n); mask++) {
                String kinds = "", tokens = "";
                for (int i = 0; i < n; i++) {
                    kinds += ((mask >> i) & 1) == 1 ? "h" : "w";
                    tokens += key(i + 1);
                }
                String record = "2\n" + ip + n + "\n" + kinds + "\n" + cert + tokens;
                int cards = Integer.bitCount(mask);
                if (cards == 0 || cards > 2 || n - cards > 3) {
                    reject(record, true);
                    continue;
                }
                try (Config c = parse(record, true)) {
                    check(c.count() == n);
                    for (int i = 1; i <= n; i++) {
                        check(c.hdmi(i) == (kinds.charAt(i - 1) == 'h'));
                        check(c.port(i) == 47620 + i && c.token(i)[0] == i);
                    }
                }
            }
        }
        String five = "2\n" + ip + "5\nwhwhw\n" + cert + keys + key(4) + key(5);
        reject(five, false);
        for (String map : new String[]{"", "whwh", "whwhww", "wwwhH", "wwmhh", " wwhh"})
            reject(five.replace("whwhw", map), true);
        reject(five.replace("5\nwhwhw", "6\nwhwhww") + key(6), true);
        reject(five.replace(key(5), key(1)), true);
        reject(five.replace(key(4), ""), true);
        reject("1"+five.substring(1), true);
        reject("3"+five.substring(1), true);
        System.out.println("Mixed HDMI/window, window-only and legacy pairing tests passed");
    }
}
