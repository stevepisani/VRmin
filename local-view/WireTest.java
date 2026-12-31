// SPDX-License-Identifier: GPL-3.0-only
package org.questvrbridge.client;
import java.io.*;
import java.net.*;

public final class WireTest {
    static void check(boolean ok) { if (!ok) throw new AssertionError(); }
    static Wire.Frame read(byte[] packet) throws IOException {
        return new Wire.Frame(new DataInputStream(new ByteArrayInputStream(packet)));
    }
    public static void main(String[] args) throws Exception {
        Inet4Address local = Wire.address("192.168.4.8");
        check(Wire.directlyConnected(local,24,Wire.address("192.168.4.11")));
        check(!Wire.directlyConnected(local,24,Wire.address("192.168.4.255")));
        check(!Wire.directlyConnected(local,24,Wire.address("192.168.5.11")));
        check(!Wire.directlyConnected(local,24,local));
        check(!Wire.directlyConnected(local,8,Wire.address("192.168.4.12")));
        for (String invalid : new String[]{"host.local","127.0.0.1","8.8.8.8","100.64.1.1",
                                          "10.1.2.256","10.01.0.1","::1","169.254.2.2"}) {
            try { Wire.address(invalid); throw new AssertionError(invalid); } catch (IOException ok) {}
        }
        byte[] good = {0,0,0,11,7,1,7,(byte)128,4,56,0,0,0,1,103};
        Wire.Frame frame = read(good);
        check(frame.key && frame.width == 1920 && frame.height == 1080 && frame.body.length == 5);
        check(read(new byte[4]).body == null);
        for(int idx : new int[]{0,3,4,5,6,7,8,10}) {
            byte[] bad = good.clone();
            bad[idx]=(byte)255;
            try { read(bad); throw new AssertionError(idx); } catch(IOException ok) {}
        }
        System.out.println("Wire tests passed");
    }
}
