// SPDX-License-Identifier: GPL-3.0-only
// Format ranking, locked startup, native video delivery and timing adapted from
// Plugview b36fe61, Copyright (c) 2026 Mauricio León. See Plugview-LICENSE.txt.
import AVFoundation
import CoreAudio
import CoreMedia
import CoreVideo
import CryptoKit
import Darwin
import Foundation

private let native422: Set<OSType> = [kCVPixelFormatType_422YpCbCr8_yuvs, kCVPixelFormatType_422YpCbCr8]
private let nv12 = kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange

// Snapshot modes once. An unplug can shrink device.formats between two reads.
private struct Mode {
    let index: Int
    let width, height: Int32
    let pixel: OSType
    let duration: CMTime

    var formatRank: Int {
        if native422.contains(pixel) { return 3 }
        if pixel == nv12 { return 2 }
        if pixel == kCVPixelFormatType_420YpCbCr8BiPlanarFullRange { return 1 }
        return 0
    }

    static func select(_ modes: [Mode], fps: Int) -> Mode? {
        let compatible = modes.filter {
            let rate = 1 / $0.duration.seconds
            return $0.width == 1920 && $0.height == 1080 && rate.isFinite &&
                abs(rate - Double(fps)) < 0.2
        }
        // Treat NTSC 59.94 and 60 as equivalent when preferring a native layout.
        return compatible.max { ($0.formatRank, 1 / $0.duration.seconds) < ($1.formatRank, 1 / $1.duration.seconds) }
    }

    static func preferred(in formats: [AVCaptureDevice.Format], fps: Int) -> Mode? {
        var choices: [Mode] = []
        for (index, format) in formats.enumerated() {
            let desc = format.formatDescription
            let dims = CMVideoFormatDescriptionGetDimensions(desc)
            for range in format.videoSupportedFrameRateRanges {
                let duration: CMTime
                if range.minFrameRate <= Double(fps) && range.maxFrameRate >= Double(fps) {
                    duration = CMTime(value: 1, timescale: CMTimeScale(fps))
                } else {
                    duration = range.minFrameDuration
                }
                choices.append(Mode(index: index, width: dims.width, height: dims.height,
                                    pixel: CMFormatDescriptionGetMediaSubType(desc), duration: duration))
            }
        }
        return select(choices, fps: fps)
    }
}

private final class Heartbeat {
    private let lock = NSLock()
    private var last = ProcessInfo.processInfo.systemUptime

    func sent() {
        lock.lock()
        last = ProcessInfo.processInfo.systemUptime
        lock.unlock()
    }

    func check() {
        lock.lock()
        let age = ProcessInfo.processInfo.systemUptime - last
        lock.unlock()
        if age > 6 { stopHDMI("No encoded frames for six seconds. Check signal or USB bandwidth and reselect.") }
    }
}

// A separate helper process runs per authenticated slot. It owns exactly one video
// input and one encoder. No global "first camera" selection or automatic switch.
final class CamLink: NSObject, AVCaptureVideoDataOutputSampleBufferDelegate {
    private let session = AVCaptureSession()
    private let video = AVCaptureVideoDataOutput()
    private let frames = DispatchQueue(label: "studio.hdmi.frames", qos: .userInteractive)
    private let beat = Heartbeat()
    private var encoder: HDMIEncoder!
    private var activity: NSObjectProtocol?
    private var observers = [NSObjectProtocol]()
    private var watchdog: DispatchSourceTimer?
    private let slot: String
    private var measured = [Double]()
    private var start = 0.0, warm = 0.0
    private var delivered = 0, skipped = 0, late = 0
    private let fps: Int
    private static var active: CamLink?

    private init(fps: Int) {
        self.fps = fps
        let n = Int(ProcessInfo.processInfo.environment["TWODESKS_SLOT"] ?? "") ?? 0
        slot = (1...5).contains(n) ? "HDMI panel \(n)" : "HDMI"
        super.init()
    }

    private static func supported(_ name: String) -> Bool {
        let words = name.lowercased().split(whereSeparator: { !$0.isLetter && !$0.isNumber })
        let parts = words.first == "elgato" ? words.dropFirst() : words[...]
        return parts.starts(with: ["cam", "link", "4k"]) || parts.starts(with: ["camlink", "4k"])
    }

    private static func handle(_ raw: String) -> String {
        SHA256.hash(data: Data(raw.utf8)).map { String(format: "%02x", $0) }.joined()
    }

    private static func cards() -> [(id: String, device: AVCaptureDevice)] {
        let devices = AVCaptureDevice.DiscoverySession(deviceTypes: [.external], mediaType: .video,
                                                       position: .unspecified).devices
        var result: [(id: String, device: AVCaptureDevice)] = []
        for device in devices {
            guard device.isConnected, !device.uniqueID.isEmpty, !device.isContinuityCamera,
                  UInt32(bitPattern: device.transportType) == kAudioDeviceTransportTypeUSB,
                  supported(device.localizedName) else { continue }
            let id = handle(device.uniqueID)
            guard !result.contains(where: { $0.id == id }) else {
                stopHDMI("Ambiguous Cam Link devices. Check USB connections.")
            }
            result.append((id, device))
        }
        return result.sorted { $0.id < $1.id }
    }

    static func list() {
        func show(_ granted: Bool) {
            guard granted else { stopHDMI("Allow Camera access for the launching app on this Mac.") }
            let rows = cards().map { ["id": $0.id, "name": $0.device.localizedName] }
            do {
                let data = try JSONSerialization.data(withJSONObject: rows)
                try FileHandle.standardOutput.write(contentsOf: data)
                exit(0)
            } catch { stopHDMI("Could not list devices.") }
        }
        switch AVCaptureDevice.authorizationStatus(for: .video) {
        case .notDetermined: AVCaptureDevice.requestAccess(for: .video, completionHandler: show)
        case .authorized: show(true)
        default: show(false)
        }
    }

    static func run(id: String, fps: Int) {
        DispatchQueue.global(qos: .userInitiated).async {
            guard AVCaptureDevice.authorizationStatus(for: .video) == .authorized,
                  let selected = cards().first(where: { $0.id == id }) else {
                stopHDMI("Selected card unavailable. Check permissions or reselect.")
            }
            let link = CamLink(fps: fps)
            active = link
            link.begin(selected.device)
        }
    }

    private func begin(_ device: AVCaptureDevice) {
        guard device.isConnected, let input = try? AVCaptureDeviceInput(device: device) else {
            stopHDMI("Could not open selected Cam Link. Close other viewers.")
        }
        activity = ProcessInfo.processInfo.beginActivity(options: [.userInitiated, .latencyCritical],
                                                         reason: "View HDMI on the local headset")
        encoder = HDMIEncoder(fps: fps) { [beat] in beat.sent() }
        let center = NotificationCenter.default
        observers.append(center.addObserver(forName: AVCaptureDevice.wasDisconnectedNotification,
                                             object: device, queue: nil) { _ in stopHDMI("Selected card disconnected.") })
        observers.append(center.addObserver(forName: AVCaptureSession.runtimeErrorNotification,
                                             object: session, queue: nil) { _ in stopHDMI("Capture session failed.") })

        session.beginConfiguration()
        if session.canSetSessionPreset(.inputPriority) { session.sessionPreset = .inputPriority }
        guard session.canAddInput(input) else { stopHDMI("Selected HDMI input is unavailable.") }
        session.addInput(input)
        video.alwaysDiscardsLateVideoFrames = true
        video.setSampleBufferDelegate(self, queue: frames)
        guard session.canAddOutput(video) else { stopHDMI("Video output unavailable.") }
        session.addOutput(video)
        let formats = device.formats
        guard let mode = Mode.preferred(in: formats, fps: fps) else {
            stopHDMI("No 1080p\(fps) mode. Set the source Mac to 1080p SDR and try --fps 30 if needed.")
        }
        // Keep the device locked across commit and startup. Reconfiguring the
        // connection after start can also reset a UVC capture device's rate.
        do { try device.lockForConfiguration() } catch { stopHDMI("Selected device busy.") }
        guard device.isConnected else { stopHDMI("Selected card disconnected.") }
        device.activeFormat = formats[mode.index]
        device.activeVideoMinFrameDuration = mode.duration
        device.activeVideoMaxFrameDuration = mode.duration
        // [] keeps uncompressed UVC input native. Request decoding only if needed.
        if mode.formatRank > 0 {
            video.videoSettings = [:]
        } else {
            guard video.availableVideoPixelFormatTypes.contains(nv12) else { stopHDMI("Unsupported compressed input.") }
            video.videoSettings = [kCVPixelBufferPixelFormatTypeKey as String: nv12]
        }
        session.commitConfiguration()
        beat.sent()
        let watch = DispatchSource.makeTimerSource(queue: .global(qos: .utility))
        watchdog = watch
        watch.schedule(deadline: .now() + 1, repeating: 1)
        watch.setEventHandler { [beat] in beat.check() }
        watch.resume()
        session.startRunning()
        let rate = 1 / device.activeVideoMinFrameDuration.seconds
        device.unlockForConfiguration()
        guard device.isConnected, session.isRunning else { stopHDMI("Selected device failed to start.") }
        let actual = rate.isFinite && rate > 0 ? String(format: "%.2f", rate) : "unknown"
        message("\(slot) | 1920 × 1080 | requested \(fps) fps | device reports \(actual) fps")
    }

    func captureOutput(_ output: AVCaptureOutput, didDrop sampleBuffer: CMSampleBuffer,
                       from connection: AVCaptureConnection) {
        late += 1
    }

    func captureOutput(_ output: AVCaptureOutput, didOutput sample: CMSampleBuffer,
                       from connection: AVCaptureConnection) {
        guard sample.isValid, let frame = sample.imageBuffer else { return }
        let now = CMClockGetTime(CMClockGetHostTimeClock())
        let delay = (now.seconds - sample.presentationTimeStamp.seconds) * 1000
        if !encoder.encode(frame, at: now) { skipped += 1 }
        if warm == 0 { warm = now.seconds + 0.5 }
        guard now.seconds >= warm else { return }
        if start == 0 { start = now.seconds; skipped = 0; late = 0; return }
        delivered += 1
        if delay.isFinite && delay >= 0 && delay < 5000 { measured.append(delay) }
        let interval = now.seconds - start
        if interval >= 5 {
            measured.sort()
            var timing = "n/a"
            if !measured.isEmpty {
                timing = String(format: "%.1f / %.1f ms", measured[measured.count/2], measured[(measured.count*95)/100])
            }
            let rate = String(format: "%.1f", Double(delivered) / interval)
            message("\(slot) | \(rate) input fps | driver to callback median / p95 \(timing) | late \(late) | skipped before encode \(skipped)")
            start = now.seconds
            delivered = 0
            skipped = 0
            late = 0
            measured.removeAll(keepingCapacity: true)
        }
    }

    static func selfTest() {
        precondition(supported("Cam Link 4K") && supported("Elgato Cam Link 4K (2)"))
        precondition(!supported("FaceTime HD Camera") && !supported("Virtual Cam Link 4K") && !supported("Cam Link Pro"))
        precondition(handle("card A") != handle("card B") && handle("card A").count == 64)
        func mode(_ i: Int, _ pixel: OSType, _ scale: Int32, _ divisor: Int64 = 1, width: Int32 = 1920) -> Mode {
            Mode(index: i, width: width, height: 1080, pixel: pixel, duration: CMTime(value: divisor, timescale: scale))
        }
        let list = [mode(0, nv12, 60), mode(1, kCVPixelFormatType_422YpCbCr8, 60000, 1001),
                    mode(2, kCMVideoCodecType_JPEG, 60), mode(3, nv12, 30000, 1001),
                    mode(4, nv12, 60, width: 3840), mode(5, nv12, 20)]
        precondition(Mode.select(list, fps: 60)?.index == 1)
        precondition(Mode.select(list, fps: 30)?.index == 3)
        precondition(Mode.select([list[0], list[2]], fps: 60)?.index == 0)
        precondition(Mode.select([list[4], list[5]], fps: 60) == nil)
        precondition(Mode.select([], fps: 60) == nil)
        message("Cam Link identity and 1080p format policy checks passed")
    }
}
