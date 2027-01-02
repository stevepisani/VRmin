# Two Desks · Studio

A modified, view-only Quest 2 viewer based on [VRmin v0.65](https://github.com/thevermin/VRmin/releases/tag/v0.65). [Based on VRmin by thevermin](https://github.com/thevermin/vrmin). Original copyright © 2026 thevermin. See [GPL v3](../LICENSE) and the [additional terms](../NOTICE.md). Preserve the notices and supply corresponding source with any distribution. No warranty.

[Plugview code audit, test results to collect and known limits](PLUGVIEW-AUDIT.md) · [Install the kit](#install-from-the-actions-kit)

## Cam Links with individual Mac windows

Use **mixed** mode on an Apple silicon Mac for one or two Elgato Cam Link 4K inputs and up to three windows from this same Mac. No Screen Sharing, QuickTime, OBS, Plugview installation or software on the HDMI source computers is needed. Each HDMI panel shows **everything** on the corresponding video output. Only capture and display material approved for this setup. Leave device management and protected video restrictions intact.

1. Start with one HDMI source. Set its external display to **1920 × 1080, 60 Hz, SDR**. Use mirroring to include its normal desktop and cursor. Connect HDMI out to Cam Link, then USB directly to the host. Add a second card on a [separate USB 3 controller](https://help.elgato.com/hc/en-us/articles/360028238651-Two-Cam-Link-4K-units-on-one-Computer-Two-USB-3-0-Root-Hubs-Needed). Verify the two buses under System Information → USB. Avoid a shared dock.
2. Follow the kit prerequisites and download instructions below. Quit previous hosts and other capture apps. From local-view run `python3 probe.py` to test one or both cards without a headset. Enter the card numbers separated by spaces. The probe uses Camera access to check ten seconds of simultaneous encoder throughput, discards every frame and opens no network connection. A pass requires at least 90% of target fps per card. This cannot detect a blank picture.
3. With the Quest connected by USB run `bash setup.sh mixed` in local-view. Allow Screen Recording to enumerate Mac windows and Camera for USB video. If Terminal has to restart, return to this folder and run `python3 host.py mixed --pair`.
4. Select sources by number in your desired order. To tell identical cards apart, plug one in first, note the short label, then attach the second and press R. A local window in position 1 can stay in front of you while you separate the HDMI panels. Test with harmless, distinct content before showing work data.
5. Once USB pairing completes, disconnect the Quest cable. Keep the cards attached. Open **Two Desks · Studio** under Unknown Sources. Scroll the top row to separate panels 2–5 or rejoin them. Tap a panel badge to pause its feed and free a decoder. Start with one card plus one window and increase gradually. Five concurrent streams and the number of floating windows depend on Quest resources and Horizon OS.
6. Restart with `python3 host.py mixed`. Use `--fps 30` for 1080p30 on both cards if needed. R then Return stops every stream for reselection. Q then Return stops the host. Use `python3 host.py mixed --pair` over USB to change the number or order of source types. The paired type sequence must match when you choose new sources. The host does not save source identities.
7. Use Universal Control and your normal Mac layout. The headset only displays video. Positioning a panel has no effect on where the pointer crosses between computers. A card carries one video signal, so Mac windows on the HDMI source cannot be detached from that signal. Stop sharing before changing cables or allowing another desktop onto that output.

The host reports input fps, driver-to-callback median and p95 time, late frames and frames skipped before encoding every five seconds. These timings exclude card buffering before the driver timestamp, encoding, network and Quest display. No claims about end-to-end latency or five live hardware decoders have been verified. Mixed mode uses TCP ports 47621–47625 on the same private subnet. Each card gets its own video-only process and bounded encoder. Each stream authenticates independently. If an active card is disconnected, reselect with R. Loss of HDMI signal alone can produce a card-generated blank screen.

The [capture audit](PLUGVIEW-AUDIT.md) explains the implementation and test procedure. The capture path adapts [Plugview](https://github.com/plugview/plugview/tree/b36fe61615cfb59ca3b9d88ff23c673151725e8f) by Mauricio León. [MIT notice](Plugview-LICENSE.txt).

## Single host · windows only

Run the host **only on your own Apple silicon Mac**. Choose one to three individual on-screen windows. The Quest can show them together or in separate resizable panels. Two Chrome windows count separately even when they belong to the same process. To show a tab by itself, move it into its own window. Switching tabs or changing the content of a selected window changes what the headset sees.

A window from Apple's Screen Sharing app on the host works as a source in the same way. The whole remote desktop inside that window is one panel. The viewer has no access to separate windows inside the remote desktop. Screen capture policies or protected content may prevent rendering. Never disable a policy to make a stream appear.

**No extra software, script, USB pairing or debug access goes on a client Mac.** Only show client screens when the client permits both the sharing session and viewing it through this device. Permission to use an Apple Account alone does not establish either. Leave existing management settings intact. If screen sharing is unavailable or prohibited, use the local windows alone.

### Prepare the Mac

1. Keep your usual [Universal Control](https://support.apple.com/en-us/102459) arrangement. It handles keyboard and pointer movement between physical Macs. Moving a headset panel does not remap screen edges or keyboard focus. Use the physical keyboard and pointing device. Clicking a headset panel never clicks the Mac.
2. For an approved remote desktop, use the host's built-in [Screen Sharing app](https://support.apple.com/guide/mac-help/share-the-screen-of-another-mac-mh14066/mac). Choose Standard if asked. From View, switch to Observe Mode. Leave Edit → Use Shared Clipboard unchecked. Open each session in its own window on the current Space. Observe is a viewer setting, not a restriction on the account's underlying privileges. Apple says Universal Clipboard is unavailable during an active Screen Sharing session.
3. Place all windows you intend to share on the active Space. Keep them open and unminimized. Window capture includes the pointer when macOS supplies it. A pointer inside a remote session also depends on what Screen Sharing renders. Coexistence with Universal Control and remote cursor visibility must be tested on the actual machines.
4. Quit the original VRmin and previous Two Desks host. No Accessibility, System & App Protection Override, Input Monitoring or automation grant is needed. This host needs macOS screen recording and local network access. No audio, clipboard, browser, remote input, network discovery, updates or telemetry are built into the new target.

## Install from the Actions kit

On the host use macOS 14.2 or newer, current Xcode Command Line Tools, Python 3.10+ with TLS 1.3, and adb on PATH. Use the same trusted private IPv4 subnet for the Mac and headset, with the Quest on Wi-Fi. Use an active en interface with a private address on the Mac. No port forwarding is needed. Setup downloads and the operating systems are outside the media transport.

Download and extract **Two-Desks-Studio** from a successful [Two Desks checks run](https://github.com/stevepisani/VRmin/actions/workflows/two-desks.yml?query=branch%3Atwo-desks). Locate the folder containing TwoDesks-debug.apk, APK.sha256, REVISION and local-view. The package identifier is org.questvrbridge.twodesks.studio. It coexists with the previous viewer. CI debug signatures vary across builds. The installer does not uninstall an existing app or erase its data to fix signature conflicts.

Attach the Quest 2 to the host by USB, authorize debugging there, then run in an interactive Terminal.

```bash
cd "$HOME/Downloads/Two-Desks-Studio/local-view"
bash setup.sh mixed
```

For just Mac windows use `bash setup.sh single` instead. The installer verifies the bundled APK checksum, builds the Mac capture executable and installs the separate Quest app. Approve screen recording for the launching app if prompted. If macOS requires a restart of Terminal, open this directory again and run `python3 host.py mixed --pair` after the install. Substitute `single` for `mixed` for just Mac windows. If multiple private addresses are listed, add `--ip YOUR_MAC_LAN_IP`.

- Enter source numbers in the panel order you want, for example `3 1 6`. N and P change pages. R refreshes. Q cancels. Only the local Terminal displays the window titles. Mixed pairing also includes the source types. Pairing data contains no list of windows, titles, account names or client credentials.
- Once pairing completes, disconnect USB. In the Quest library under Unknown Sources launch **Two Desks · Studio**. Source 1 stays in the main panel. Choose **Separate** for the other panels and position the new panels with Horizon OS. Use **Rejoin** if the OS suspends other tasks. The tiled view keeps decoders together.
- In the host Terminal, press R then Return to stop all streams and choose again. Q then Return or Ctrl-C stops the host. A closed, minimized or unavailable source stops its panel. No replacement window or full screen is selected automatically.
- In window-only mode, on later runs use `python3 host.py single` in the same folder. You choose windows anew. Pairing fixes the number of available slots. Picking fewer leaves unused slots idle. Pair again with USB to change the slot count, change the host address or refresh the 30-day certificate.
- Stop running hosts and run `python3 host.py revoke` to remove this build's local keys. Remove Two Desks · Studio from the Quest to erase its local pairing. Only authorize trusted computers for ADB because the APK is debuggable.

### What to verify before using real work data

Start with test content. Run a clock, a Chrome profile window and an approved test Screen Sharing window. Check pointer visibility, keyboard focus after crossing each Universal Control edge, and whether the second Mac's live pointer appears. Check that each panel continues after detaching or rejoining another. Cover a selected window, then close or minimize it. The panel should stop or clear without substituting a desktop. Try resizing, sleep/wake and Wi-Fi loss. Verify you can recover with R. Headset multiwindow behavior, text legibility, concurrent hardware decoders and simultaneous Screen Sharing with Universal Control require real-device verification.

To test the transport independently, deny WAN access at the router on a test network while keeping LAN routing and Wi-Fi active. Reconnect already paired devices and check the router's traffic. Avoid using a client laptop for this test. The viewer restricts its own traffic. It does not firewall macOS, Horizon OS, iCloud or any cloud applications.

### Build and transport

Window capture reuses the pinned upstream H.264 encoder and the Quest uses its StreamDecoder. HDMI uses a dedicated VideoToolbox encoder. Each selected window is bound to a window ID and owner PID. A separate ScreenCaptureKit desktop-independent window filter enables the system cursor, excludes child windows and disables audio. Up to 1600 × 1000, 30 fps and a target of 8 Mbps per window. The local picker never publishes titles. Each slot gets an independent TLS 1.3 connection on TCP 47621–47623 for windows only or 47621–47625 for mixed sources, its own random 32-byte capability and one common server certificate pinned via USB. The server accepts only directly attached private IPv4 peers. The Quest binds to a private on-link Wi-Fi address. The client sends its credential after certificate verification and no further application messages. No remote window selection or control protocol is implemented.

For a source checkout use JDK 17, Gradle 8.9, Android SDK Platform 34 and build-tools 34.0.0. Set ANDROID_HOME. In local-view run `bash check.sh` for Python and Java checks including synthetic video, up to five independent TLS channels, rejected credentials, malformed records, cursor policy, and the capture executable's offline self-test on macOS. Use `python3 build.py quest` to build the debug APK. Running `bash setup.sh single` in the checkout builds both sides and installs the viewer. Initial dependency downloads require internet.

### Legacy whole-display mode

For two computers you own and administer, `bash setup.sh 1` on the first Mac and `bash setup.sh 2` on the second still pair entire main displays in the new viewer. This is a separate workflow and explicitly requires running the host on both computers. Do not use it for client machines. Use `python3 host.py serve` to restart a legacy host. Switching modes replaces the viewer's pairing for the other mode. The previous application has its own credentials.
