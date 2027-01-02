// SPDX-License-Identifier: GPL-3.0-only
// One encoder per authenticated HDMI panel. No preview surface, audio, or file output.
import Foundation
import CoreMedia
import CoreVideo
import VideoToolbox
import Darwin

func stopHDMI(_ reason: String) -> Never {
    message("HDMI stopped. " + reason)
    exit(2)
}

// Packed camera frames need one conversion for the AVC encoder. A video-range
// NV12 input can be handed straight to VideoToolbox. Never queue raw frames.
private final class EncoderInput {
    private var transfer: VTPixelTransferSession?
    private var pool: CVPixelBufferPool?

    func prepare(_ frame: CVPixelBuffer) -> CVPixelBuffer? {
        if CVPixelBufferGetPixelFormatType(frame) == kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange {
            return frame
        }
        if transfer == nil {
            guard VTPixelTransferSessionCreate(allocator: nil, pixelTransferSessionOut: &transfer) == noErr else {
                stopHDMI("Could not start pixel transfer.")
            }
            let attributes: [String: Any] = [
                kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange,
                kCVPixelBufferWidthKey as String: 1920,
                kCVPixelBufferHeightKey as String: 1080,
                kCVPixelBufferIOSurfacePropertiesKey as String: [String: Any]()
            ]
            guard CVPixelBufferPoolCreate(nil, nil, attributes as CFDictionary, &pool) == kCVReturnSuccess else {
                stopHDMI("Could not create the camera frame pool.")
            }
        }
        guard let transfer, let pool else { stopHDMI("No pixel transfer session.") }
        var dest: CVPixelBuffer?
        let limit = [kCVPixelBufferPoolAllocationThresholdKey as String: 4] as CFDictionary
        let result = CVPixelBufferPoolCreatePixelBufferWithAuxAttributes(nil, pool, limit, &dest)
        if result == kCVReturnWouldExceedAllocationThreshold { return nil }
        guard result == kCVReturnSuccess, let dest,
              VTPixelTransferSessionTransferImage(transfer, from: frame, to: dest) == noErr else {
            stopHDMI("Pixel format conversion failed. Use 1080p SDR.")
        }
        return dest
    }
}

final class HDMIEncoder {
    private let codec: VTCompressionSession
    private let input = EncoderInput()
    private let pending = DispatchSemaphore(value: 2)
    private let emitted: () -> Void
    private var first = true

    init(fps: Int, test: Bool = false, emitted: @escaping () -> Void) {
        self.emitted = emitted
        var session: VTCompressionSession?
        // The hosted macOS test VM may provide only the software codec.
        let options: CFDictionary? = test ? nil : [
            kVTVideoEncoderSpecification_EnableLowLatencyRateControl as String: true,
            kVTVideoEncoderSpecification_RequireHardwareAcceleratedVideoEncoder as String: true
        ] as CFDictionary
        let status = VTCompressionSessionCreate(allocator: nil, width: 1920, height: 1080,
            codecType: kCMVideoCodecType_H264, encoderSpecification: options,
            imageBufferAttributes: nil, compressedDataAllocator: nil,
            outputCallback: nil, refcon: nil, compressionSessionOut: &session)
        guard status == noErr, let session else {
            stopHDMI("Cannot start H.264 encoder (\(status)). Close other captures and retry.")
        }
        codec = session
        func set(_ key: CFString, _ value: CFTypeRef) {
            let result = VTSessionSetProperty(session, key: key, value: value)
            if result != noErr { message("HDMI encoder setting \(key) returned \(result)") }
        }
        set(kVTCompressionPropertyKey_RealTime, kCFBooleanTrue)
        set(kVTCompressionPropertyKey_AllowFrameReordering, kCFBooleanFalse)
        set(kVTCompressionPropertyKey_MaxFrameDelayCount, NSNumber(value: 0))
        set(kVTCompressionPropertyKey_ProfileLevel, kVTProfileLevel_H264_High_AutoLevel)
        set(kVTCompressionPropertyKey_ExpectedFrameRate, NSNumber(value: fps))
        set(kVTCompressionPropertyKey_MaxKeyFrameInterval, NSNumber(value: fps))
        set(kVTCompressionPropertyKey_AverageBitRate, NSNumber(value: fps == 60 ? 16_000_000 : 10_000_000))
        guard VTCompressionSessionPrepareToEncodeFrames(session) == noErr else {
            stopHDMI("Could not prepare the video encoder.")
        }
    }

    // Called on a serial queue. Drop before compression if network or codec
    // backpressure would create a queue. Never drop an encoded reference frame.
    func encode(_ source: CVPixelBuffer, at time: CMTime) -> Bool {
        guard CVPixelBufferGetWidth(source) == 1920, CVPixelBufferGetHeight(source) == 1080 else {
            stopHDMI("Signal size changed. Set the source to 1920 × 1080 and reselect.")
        }
        guard pending.wait(timeout: .now()) == .success else { return false }
        guard let frame = input.prepare(source) else { pending.signal(); return false }
        let key: CFDictionary? = first ? [kVTEncodeFrameOptionKey_ForceKeyFrame as String: true] as CFDictionary : nil
        first = false
        let status = VTCompressionSessionEncodeFrame(codec, imageBuffer: frame,
            presentationTimeStamp: time, duration: .invalid, frameProperties: key, infoFlagsOut: nil) {
                [pending, emitted] status, flags, sample in
                defer { pending.signal() }
                if flags.contains(.frameDropped) { return }
                guard status == noErr, let sample, let annex = Encoder.toAnnexB(sample), !annex.0.isEmpty else {
                    stopHDMI("H.264 output failed (\(status)).")
                }
                // Type 7, key flag, 1920 × 1080 in network byte order, Annex B.
                var packet = Data([7, annex.1 ? 1 : 0, 0x07, 0x80, 0x04, 0x38])
                packet.append(annex.0)
                writePacket(packet)
                emitted()
        }
        guard status == noErr else { stopHDMI("VideoToolbox failed (\(status)).") }
        return true
    }

    // Camera-free integration test. Each pattern exercises a different input path.
    static func synthetic() {
        let encoder = HDMIEncoder(fps: 60, test: true, emitted: {})
        for (i, format) in [kCVPixelFormatType_422YpCbCr8_yuvs, kCVPixelFormatType_422YpCbCr8,
                            kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange].enumerated() {
            var frame: CVPixelBuffer?
            let props = [kCVPixelBufferIOSurfacePropertiesKey as String: [String:Any]()] as CFDictionary
            guard CVPixelBufferCreate(nil, 1920, 1080, format, props, &frame) == kCVReturnSuccess, let frame,
                  CVPixelBufferLockBaseAddress(frame, []) == kCVReturnSuccess else { stopHDMI("Test buffer failed.") }
            if CVPixelBufferIsPlanar(frame) {
                for p in 0..<CVPixelBufferGetPlaneCount(frame) {
                    memset(CVPixelBufferGetBaseAddressOfPlane(frame, p)!, 128,
                           CVPixelBufferGetBytesPerRowOfPlane(frame,p) * CVPixelBufferGetHeightOfPlane(frame,p))
                }
            } else {
                memset(CVPixelBufferGetBaseAddress(frame)!, Int32(64 + 32*i), CVPixelBufferGetBytesPerRow(frame) * 1080)
            }
            CVPixelBufferUnlockBaseAddress(frame, [])
            precondition(encoder.encode(frame, at: CMTime(value: Int64(i), timescale: 60)))
            precondition(VTCompressionSessionCompleteFrames(encoder.codec, untilPresentationTimeStamp: .invalid) == noErr)
        }
    }
}
