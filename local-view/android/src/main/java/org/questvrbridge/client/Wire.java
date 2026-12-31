// SPDX-License-Identifier: GPL-3.0-only
package org.questvrbridge.client;
import java.io.*;
import java.net.*;

final class Wire {
    private Wire() {}
    static final int PORT = 47621;
    static final int MAX = 4194304;

    static Inet4Address address(String text) throws IOException {
        String[] fields = text.split("\\.", -1);
        if (fields.length != 4) throw new IOException("Expected IPv4");
        byte[] ip = new byte[4];
        for (int i = 0; i < 4; ++i) {
            if (!fields[i].matches("0|[1-9][0-9]{0,2}") || Integer.parseInt(fields[i]) > 255)
                throw new IOException("Invalid IPv4");
            ip[i] = (byte)Integer.parseInt(fields[i]);
        }
        Inet4Address target = (Inet4Address)InetAddress.getByAddress(ip);
        if (!target.isSiteLocalAddress()) throw new IOException("Expected private IPv4");
        return target;
    }

    static boolean directlyConnected(InetAddress local, int bits, Inet4Address target) {
        if (!(local instanceof Inet4Address) || !local.isSiteLocalAddress()
                || !target.isSiteLocalAddress() || target.equals(local) || bits < 8 || bits > 30)
            return false;
        byte[] a = local.getAddress(), b = target.getAddress();
        int min = (a[0] & 255) == 10 ? 8 : ((a[0] & 255) == 172 ? 12 : 16);
        if (bits < min) return false;
        int left = java.nio.ByteBuffer.wrap(a).getInt();
        int right = java.nio.ByteBuffer.wrap(b).getInt();
        int mask = -1 << (32 - bits);
        return (left & mask) == (right & mask) && (right & ~mask) != 0 && (right & ~mask) != ~mask;
    }

    static final class Frame {
        final int width, height;
        final boolean key;
        final byte[] body;
        Frame(DataInputStream in) throws IOException {
            int length = in.readInt();
            if (length == 0) { body = null; key = false; width = height = 0; return; }
            if (length < 11 || length > MAX) throw new IOException("Invalid frame size");
            if (in.readUnsignedByte() != 7) throw new IOException("Not desktop video");
            int flags = in.readUnsignedByte();
            if (flags > 1) throw new IOException("Unknown frame flags");
            key = flags == 1;
            width = in.readUnsignedShort();
            height = in.readUnsignedShort();
            if (width < 64 || width > 1920 || height < 64 || height > 1200 || ((width | height) & 1) != 0)
                throw new IOException("Invalid dimensions");
            body = new byte[length - 6];
            in.readFully(body);
            if (body[0] != 0 || body[1] != 0 || body[2] != 0 || body[3] != 1)
                throw new IOException("Not Annex B");
        }
    }
}
