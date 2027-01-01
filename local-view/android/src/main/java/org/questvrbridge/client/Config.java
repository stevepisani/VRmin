// SPDX-License-Identifier: GPL-3.0-only
package org.questvrbridge.client;

import java.io.*;
import java.net.Inet4Address;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import java.util.Base64;

/** USB pairing records. A malformed single-host file must never select an old desktop. */
final class Config implements AutoCloseable {
    static final int MAX_WINDOWS = 3;
    final Inet4Address ip;
    final byte[] der;
    private final byte[][] tokens;

    private Config(Inet4Address ip, byte[] der, byte[][] tokens) {
        this.ip = ip;
        this.der = der;
        this.tokens = tokens;
    }

    int count() { return tokens.length; }

    // A legacy record contains exactly one endpoint, even for the second computer.
    int port(int slot) throws IOException {
        if (slot < 1 || slot > count()) throw new IOException("Missing slot");
        return Wire.PORT + slot - 1;
    }

    byte[] token(int slot) throws IOException {
        if (slot < 1 || slot > count()) throw new IOException("Missing slot");
        return tokens[slot-1];
    }

    private static byte[] decode(String line) throws IOException {
        try {
            byte[] bytes = Base64.getDecoder().decode(line);
            if (bytes.length == 0 || !Base64.getEncoder().encodeToString(bytes).equals(line))
                throw new IOException("Invalid pairing data");
            return bytes;
        } catch (IllegalArgumentException e) {
            throw new IOException("Invalid pairing data");
        }
    }

    static Config read(InputStream input, boolean single) throws IOException {
        // The expected certificate is around 1 KiB. Bound the file before parsing any fields.
        byte[] buf = new byte[16384];
        int total = 0;
        try {
            while (total < buf.length) {
                int n = input.read(buf, total, buf.length - total);
                if (n < 0) break;
                total += n;
            }
            if (total == buf.length) throw new IOException("Pairing file too large");
            String[] lines = new String(buf, 0, total, StandardCharsets.US_ASCII).split("\n", -1);
            int end = lines.length;
            if (lines[end-1].isEmpty()) --end;
            int count = 1;
            int cert = 1;
            if (single) {
                if (end < 5 || !"1".equals(lines[0]) || !lines[2].matches("[1-3]"))
                    throw new IOException("Unknown single-host format");
                count = Integer.parseInt(lines[2]);
                cert = 3;
            }
            if (end != cert + 1 + count) throw new IOException("Wrong credential count");
            Inet4Address ip = Wire.address(lines[single ? 1 : 0]);
            byte[] der = decode(lines[cert]);
            byte[][] tokens = new byte[count][];
            for (int i = 0; i < count; i++) {
                tokens[i] = decode(lines[cert+1+i]);
                if (tokens[i].length != 32) throw new IOException("Invalid credential size");
                for (int j = 0; j < i; j++) {
                    if (Arrays.equals(tokens[j], tokens[i])) throw new IOException("Duplicate credential");
                }
            }
            return new Config(ip, der, tokens);
        } finally {
            Arrays.fill(buf, (byte)0);
        }
    }

    @Override public void close() {
        for (byte[] token : tokens) Arrays.fill(token, (byte)0);
    }
}
