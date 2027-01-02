// SPDX-License-Identifier: GPL-3.0-only
// Only the isolated DeskEncoder and Encoder.toAnnexB from VRmin are linked.
import Foundation
import CoreGraphics
import CoreVideo
import ScreenCaptureKit
import CoreMedia
import Darwin

func message(_ s: String) {
    FileHandle.standardError.write(Data((s + "\n").utf8))
}

private enum Request: Equatable {
    case permission, list, display, window(CGWindowID, pid_t), selfTest, cards, hdmi(String, Int), codecTest

    init?(_ args: [String]) {
        switch args {
        case []: self = .display
        case ["--permission"]: self = .permission
        case ["--list"]: self = .list
        case ["--cards"]: self = .cards
        case ["--codec-test"]: self = .codecTest
        case ["--self-test"]: self = .selfTest
        default:
            if args.count == 3, args[0] == "--hdmi",
               args[1].utf8.count == 64, args[1].utf8.allSatisfy({ (48...57).contains($0) || (97...102).contains($0) }),
               ["30", "60"].contains(args[2]), let rate = Int(args[2]) {
                self = .hdmi(args[1], rate)
                return
            }
            guard args.count == 3, args[0] == "--window",
                  let id = CGWindowID(args[1]), id != kCGNullWindowID,
                  let pid = pid_t(args[2]), pid > 0 else { return nil }
            self = .window(id, pid)
        }
    }

    func matches(_ id: CGWindowID, _ pid: pid_t, onScreen: Bool) -> Bool {
        self == .window(id, pid) && onScreen
    }
}

private struct Size: Equatable {
    let width: Int
    let height: Int

    // Even YUV dimensions, bounded for three decoders. Scaling preserves the
    // aspect ratio during a resize while the new dimensions settle.
    init(_ w: Int, _ h: Int, window: Bool) {
        let maxWidth = window ? 1600 : 1920
        let maxHeight = window ? 1000 : 1200
        let ratio = min(Double(maxWidth)/Double(w), Double(maxHeight)/Double(h))
        width = max(64, min(maxWidth, Int(Double(w) * ratio) / 2 * 2))
        height = max(64, min(maxHeight, Int(Double(h) * ratio) / 2 * 2))
    }
}

private func eligible(_ window: SCWindow) -> Bool {
    window.windowID != kCGNullWindowID && window.isOnScreen && window.windowLayer == 0 &&
        window.frame.width >= 64 && window.frame.height >= 64 &&
        (window.owningApplication?.processID ?? 0) > 0
}

private func windows() async throws -> [SCWindow] {
    let content = try await SCShareableContent.excludingDesktopWindows(true, onScreenWindowsOnly: true)
    return content.windows.filter(eligible)
}

private func listWindows() async throws {
    // This local-only command never starts a stream. Window titles are untrusted data.
    let entries = try await windows().compactMap { (w: SCWindow) -> [String: Any]? in
        guard let owner = w.owningApplication else { return nil }
        return ["id": w.windowID, "pid": owner.processID, "app": owner.applicationName,
                "title": w.title ?? "", "width": Int(w.frame.width),
                "height": Int(w.frame.height), "onScreen": w.isOnScreen]
    }
    let json = try JSONSerialization.data(withJSONObject: entries)
    try FileHandle.standardOutput.write(contentsOf: json)
}

// Keep binary stdout identical for both encoders. Each process serves one panel.
private let stdoutLock = NSLock()
func writePacket(_ packet: Data) {
    guard (11...4_194_304).contains(packet.count) else {
        message("Invalid encoded frame length")
        exit(2)
    }
    var length = UInt32(packet.count).bigEndian
    var frame = Data(bytes: &length, count: 4)
    frame.append(packet)
    stdoutLock.lock()
    defer { stdoutLock.unlock() }
    do { try FileHandle.standardOutput.write(contentsOf: frame) }
    catch { exit(0) }
}

private final class Display: NSObject, SCStreamOutput, SCStreamDelegate {
    private let queue = DispatchQueue(label: "twodesks.frames")
    private var capture: SCStream?
    private let encoder: DeskEncoder

    init(window: Bool) {
        encoder = DeskEncoder(send: writePacket, bitrate: window ? 8_000_000 : 12_000_000)
        super.init()
    }

    private func configuration(_ size: Size, window: Bool) -> SCStreamConfiguration {
        let config = SCStreamConfiguration()
        config.width = size.width
        config.height = size.height
        if window {
            config.ignoreShadowsSingleWindow = true
            config.includeChildWindows = false
            config.scalesToFit = true
            config.preservesAspectRatio = true
        }
        config.pixelFormat = kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange
        config.minimumFrameInterval = CMTime(value: 1, timescale: 30)
        config.queueDepth = 3
        config.showsCursor = true
        config.capturesAudio = false
        return config
    }

    private func start(_ filter: SCContentFilter, size: Size, window: Bool) async throws -> SCStream {
        let stream = SCStream(filter: filter, configuration: configuration(size, window: window), delegate: self)
        try stream.addStreamOutput(self, type: .screen, sampleHandlerQueue: queue)
        capture = stream
        try await stream.startCapture()
        message("Serving \(window ? "one window" : "the main display") at \(size.width) x \(size.height), up to 30 fps with cursor")
        return stream
    }

    func beginDesktop() async throws {
        let content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: true)
        guard let screen = content.displays.first(where: { $0.displayID == CGMainDisplayID() }),
              screen.width > 0, screen.height > 0 else {
            message("No main display. Unlock this Mac and retry.")
            exit(2)
        }
        let filter = SCContentFilter(display: screen, excludingWindows: [])
        _ = try await start(filter, size: Size(screen.width, screen.height, window: false), window: false)
    }

    private func selected(_ request: Request) async throws -> SCWindow {
        guard let match = try await windows().first(where: {
            guard let owner = $0.owningApplication else { return false }
            return request.matches($0.windowID, owner.processID, onScreen: $0.isOnScreen)
        }) else {
            message("Selected window is no longer available. Bring it on screen and select it again.")
            exit(2)
        }
        return match
    }

    func beginWindow(_ request: Request) async throws {
        let original = try await selected(request)
        let filter = SCContentFilter(desktopIndependentWindow: original)
        var current = Size(Int(original.frame.width), Int(original.frame.height), window: true)
        let stream = try await start(filter, size: current, window: true)
        var previous = current
        // Never replace the original filter, even if another window has the same title.
        // Stop on close, minimize or owner change. Reconfigure only after a stable resize.
        while true {
            try await Task.sleep(nanoseconds: 750_000_000)
            let live = try await selected(request)
            let next = Size(Int(live.frame.width), Int(live.frame.height), window: true)
            if next != current, next == previous {
                try await stream.updateConfiguration(configuration(next, window: true))
                encoder.requestKey()
                current = next
            }
            previous = next
        }
    }

    func stream(_ stream: SCStream, didOutputSampleBuffer sample: CMSampleBuffer, of type: SCStreamOutputType) {
        guard type == .screen, sample.isValid, let frame = sample.imageBuffer else { return }
        if let items = CMSampleBufferGetSampleAttachmentsArray(sample, createIfNecessary: false)
              as? [[SCStreamFrameInfo: Any]], let status = items.first?[.status] as? Int,
              status != SCFrameStatus.complete.rawValue { return }
        encoder.encode(frame)
    }

    func stream(_ stream: SCStream, didStopWithError error: Error) {
        message("Capture stopped (code \((error as NSError).code)).")
        exit(1)
    }
}

private func selfTest() {
    precondition(Request([]) == .display)
    let id = String(repeating: "a", count: 64)
    precondition(Request(["--hdmi", id, "60"]) == .hdmi(id, 60))
    for invalid in [["--hdmi"], ["--hdmi", id], ["--hdmi", "0", "30"], ["--hdmi", id, "120"],
                    ["--hdmi", String(repeating: "z", count: 64), "60"], ["--cards", "1"]] {
        precondition(Request(invalid) == nil)
    }
    precondition(Request(["--cards"]) == .cards)
    CamLink.selfTest()
    for invalid in [["--window"], ["--window", "1"], ["--window", "0", "9"],
                    ["--window", "7", "-1"], ["--window", "2", "3", "4"], ["--unknown"]] {
        precondition(Request(invalid) == nil)
    }
    let request = Request(["--window", "12", "34"])!
    precondition(request.matches(12, 34, onScreen: true))
    precondition(!request.matches(12, 35, onScreen: true))
    precondition(!request.matches(13, 34, onScreen: true))
    precondition(!request.matches(12, 34, onScreen: false))
    for (w, h) in [(1440, 900), (1067, 600), (480, 1080), (3840, 2160), (8192, 65)] {
        let size = Size(w, h, window: true)
        precondition((64...1600).contains(size.width) && (64...1000).contains(size.height))
        precondition(size.width % 2 == 0 && size.height % 2 == 0)
    }
    message("Window selection and capture geometry checks passed")
}

@main
struct Main {
    private static var active: Display?
    static func main() {
        guard let request = Request(Array(CommandLine.arguments.dropFirst())) else {
            message("Usage: capture [--permission | --list | --window ID PID | --cards | --hdmi ID 30|60 | --self-test]")
            exit(2)
        }
        if request == .selfTest { selfTest(); return }
        if request == .codecTest { HDMIEncoder.synthetic(); return }
        if request == .cards { CamLink.list(); dispatchMain() }
        if case let .hdmi(id, fps) = request {
            CamLink.run(id: id, fps: fps)
            dispatchMain()
        }
        guard CGPreflightScreenCaptureAccess() || CGRequestScreenCaptureAccess() else {
            message("Allow screen recording for the launching app, quit it and relaunch. No Accessibility override is needed.")
            exit(1)
        }
        if request == .permission { return }
        Task {
            do {
                switch request {
                case .list:
                    try await listWindows()
                    exit(0)
                case .window:
                    let display = Display(window: true)
                    active = display
                    try await display.beginWindow(request)
                case .display:
                    let display = Display(window: false)
                    active = display
                    try await display.beginDesktop()
                default:
                    exit(2)
                }
            } catch {
                message("Capture operation failed (code \((error as NSError).code)).")
                exit(1)
            }
        }
        dispatchMain()
    }
}
