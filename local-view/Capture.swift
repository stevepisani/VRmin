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

final class Display: NSObject, SCStreamOutput, SCStreamDelegate {
    private let encoder = DeskEncoder(send: { packet in
        guard packet.count <= 4_194_304 else {
            message("Encoded frame exceeds limit")
            exit(2)
        }
        var length = UInt32(packet.count).bigEndian
        var frame = Data(bytes: &length, count: 4)
        frame.append(packet)
        do { try FileHandle.standardOutput.write(contentsOf: frame) }
        catch { exit(0) }
    }, bitrate: 12_000_000)
    private let queue = DispatchQueue(label: "vrmin.local.frames")
    private var capture: SCStream?

    func begin() async throws {
        let content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: true)
        guard let screen = content.displays.first(where: { $0.displayID == CGMainDisplayID() }) else {
            message("No main display. Unlock this Mac and retry.")
            exit(2)
        }
        let filter = SCContentFilter(display: screen, excludingWindows: [])
        let config = SCStreamConfiguration()
        let ratio = min(1920.0 / Double(screen.width), 1200.0 / Double(screen.height))
        config.width = max(64, Int(Double(screen.width) * ratio) / 2 * 2)
        config.height = max(64, Int(Double(screen.height) * ratio) / 2 * 2)
        config.pixelFormat = kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange
        config.minimumFrameInterval = CMTime(value: 1, timescale: 30)
        config.queueDepth = 3
        config.showsCursor = true
        config.capturesAudio = false
        let stream = SCStream(filter: filter, configuration: config, delegate: self)
        try stream.addStreamOutput(self, type: .screen, sampleHandlerQueue: queue)
        self.capture = stream
        try await stream.startCapture()
        message("Serving the main display at \(config.width) x \(config.height), up to 30 fps, including the cursor")
    }

    func stream(_ stream: SCStream, didOutputSampleBuffer sample: CMSampleBuffer, of type: SCStreamOutputType) {
        guard type == .screen, sample.isValid, let frame = sample.imageBuffer else { return }
        if let items = CMSampleBufferGetSampleAttachmentsArray(sample, createIfNecessary: false)
              as? [[SCStreamFrameInfo: Any]], let status = items.first?[.status] as? Int,
              status != SCFrameStatus.complete.rawValue { return }
        encoder.encode(frame)
    }

    func stream(_ stream: SCStream, didStopWithError error: Error) {
        message("Capture stopped: \(error.localizedDescription)")
        exit(1)
    }
}

@main
struct Main {
    static let display = Display()
    static func main() {
        guard CGPreflightScreenCaptureAccess() || CGRequestScreenCaptureAccess() else {
            message("Allow screen recording for the launching app, quit it and relaunch. No Accessibility override is needed.")
            exit(1)
        }
        if CommandLine.arguments.contains("--permission") { return }
        Task {
            do { try await display.begin() }
            catch { message("Cannot capture: \(error.localizedDescription)"); exit(1) }
        }
        dispatchMain()
    }
}
