# Two Desks

Modified 2026-12-30 from [VRmin v0.65](https://github.com/thevermin/VRmin/releases/tag/v0.65). [Based on VRmin by thevermin](https://github.com/thevermin/vrmin). Independent experimental build. Original copyright © 2026 thevermin. Distributed under [GPL v3](../LICENSE) with the [additional terms](../NOTICE.md). Keep both notices and the source with any distribution. No warranty.

## What it does

This target sends one main display per Apple silicon Mac to a separate Quest 2 panel app. Both video streams can run together. The main panel displays them side by side. **Separate Mac 2** asks Horizon OS for a second resizable window. If your firmware suspends a background window, close the second window or choose **Bring Mac 2 back** to use the single panel. Enlarge the panel horizontally for the best text size.

Each Mac embeds its cursor with ScreenCaptureKit. Use the physical keyboard and trackpad on that Mac. The app has no remote input, clipboard, file sharing, audio, virtual monitor, independent Chrome window capture, game launcher or update checks. It shows the current main display, including notifications. A cursor on a different physical monitor will be outside the stream. The physical displays stay on. This is a monitor experiment, not a simultaneous login to two computers with one keyboard.

## Setup

The new code lives under `local-view/`. Start in that directory on both Macs. Leave the stock clients closed and disable their automatic startup for a local-only trial. If you granted VRmin Host System & App Protection Override, you can turn that grant off for this experiment. **Two Desks only needs permission to record the screen and use the local network.** macOS may attribute capture to Terminal or whichever app launched Python. Use a test account and keep sensitive screens closed until you have verified the trial.

1. Use Apple silicon, macOS 14.2 or newer, Xcode Command Line Tools with a current macOS SDK, Python 3.10+ with OpenSSL and TLS 1.3, and Android platform tools on both Macs. Set both machines and the Quest on the same trusted, non-isolated IPv4 subnet. The Quest must use Wi-Fi. Use a regular private LAN without a VPN.
2. If using the Two-Desks artifact from a successful GitHub Actions build, extract a copy on each Mac. It includes the Android APK, its SHA-256 file and the source for this target. Proceed to step 3. Different CI builds have different debug signing keys. If a signature mismatch occurs, stop and decide whether to remove the previous Two Desks app and re-pair both Macs. The scripts never uninstall an app.

   Building from the repo instead? On Mac 1 only, install a JDK 17 and Gradle 8.9 on PATH and the Android SDK with platform android-34 and build-tools 34.0.0. Set ANDROID_HOME. If needed use Android Studio's SDK Manager. The first build needs internet access for Gradle dependencies. No SDK licenses are accepted by the scripts.
3. Connect the Quest by USB to Mac 1, authorize debugging, and run `bash setup.sh 1`. It checks the code, builds the separate debug APK, installs only org.questvrbridge.localview, pairs slot 1 and starts the listener. A first-time screen recording grant can require quitting Terminal, reopening it, and running `python3 host.py serve` in this folder. Leave the host running.
4. Move the USB cable to Mac 2. Authorize USB debugging there. In its own copy of this folder, run `bash setup.sh 2`. It skips Android compilation and pairs only slot 2. If either Mac has multiple active private interfaces, select the local address with `--ip`, for example `bash setup.sh 2 --ip 192.168.1.20`. Use your actual address.
5. Unplug USB. In Library → Unknown Sources, open **Two Desks**. The two cards should independently show a live cursor and text. Accept the incoming local connection if prompted by the Mac firewall. Do not enable port forwarding. No Steam or stock VRmin host needs to run.
6. Stop with Ctrl-C on each Mac. Later, run `python3 host.py serve` on each. Re-pair only the affected slot after 30 days, a network address change or a reinstall, using `python3 host.py pair 1` or `python3 host.py pair 2`. Quit the old host first. Re-pair with the original debug signing key on Mac 1 if rebuilding the app.

## Boundaries and checks

The app uses TCP 47621. Each Mac listens on one explicitly selected private IPv4 address on an active en interface. The client accepts numeric private addresses on a directly attached Wi-Fi subnet. Each slot has its own self-signed certificate pinned over USB and a random 32-byte token in a private app file. It uses TLS 1.3, checks the certificate before sending that token, and then accepts only bounded H.264 desktop frames or heartbeats. After authentication the Mac closes the session on further application input. A new client waits if a slot is occupied. The host has no outbound connections. The protocol provides no DNS, relay or public server. The APK is debuggable for USB provisioning. An authorized ADB computer can read it, so only authorize trusted machines. Keep the host state directory private.

This design scopes LAN-only behavior to the streaming programs. Other software and the operating systems may use the internet. For a stronger test, deny WAN access for the test devices at the router, keep LAN connectivity and disable alternate uplinks. Reconnect both screens from a cold start. A completely offline Mac cannot reach cloud AI services. For regular work, isolate the viewer and its display traffic while leaving the Macs' normal app connectivity intact. No OS firewall rules or router settings are changed by this code.

Run `bash check.sh` with JDK 17 for offline protocol, extraction and guard tests plus Mac compilation. The integration test runs two Java TLS clients against Python servers on loopback. It exercises pin and credential rejection, two simultaneous sessions, heartbeats and continuation after one stream closes using synthetic H.264-shaped data. It never accesses your screen or stored credentials. Run `python3 build.py quest` for the actual Android build. Source review and the tests do not establish performance, device compatibility, or complete network isolation. Check the following before using real work data.

- Open a different synthetic clock or scrolling page on each Mac. Both should update continuously. Verify both pointers move and can change shape over text. Test with the stock host quit and all Accessibility grants for it revoked.
- Use the headset controller to tap the desktop. Nothing should click on either Mac. Copy a dummy string on one Mac and check for no changes on the other, with Universal Clipboard and other sync tools disabled.
- Close one host. The other must keep updating, with no stale image in the disconnected panel after the timeout. Restart that host, then try separating and rejoining the panels. Test screen lock, sleep and Wi-Fi loss.
- With internet blocked, restart and reconnect. Inspect router traffic for both private addresses. Verify no public service is needed, and that a wrong slot credential or expired certificate fails closed. Neither blocking nor this test controls other devices on the network.

To remove access, stop the hosts, run `python3 host.py revoke` on each and remove **Two Desks** in the headset. That deletes the per-Mac credentials and the viewer's pairing records. Remove any screen recording grant you no longer need. The stock VRmin app is separate.

## Code paths

The build checks the original Git blob IDs and extracts only `Encoder.toAnnexB` and `DeskEncoder` from the pinned renderer. The new capture has no event tap. The isolated Android project imports only the upstream StreamDecoder and adjusts its input bound and timestamps. A separate decoder, socket and retry loop own each slot. Video is H.264 up to 1920 × 1200, 30 fps and a target of 12 Mbps per Mac. Actual fidelity, latency, two-decoder capacity and multiwindow behavior on Quest 2 require hardware testing.
