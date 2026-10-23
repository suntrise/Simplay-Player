// Simplay's stereo balance for the AVPlayer backend. The upstream setBalance is a no-op.
// The tap changes decoded PCM in-place, preserving the source, clock, seek and playback rate.
import AVFoundation
import AudioToolbox
import MediaToolbox

final class BalanceProcessor {
  private let lock = NSLock()
  private var balance: Float = 0
  private var inputEnergy = [Double](repeating: 0, count: 2)
  private var outputEnergy = [Double](repeating: 0, count: 2)
  private var frames: Int64 = 0
  private var format = AudioStreamBasicDescription()

  func prepare(_ info: AudioStreamBasicDescription) {
    lock.lock()
    format = info
    lock.unlock()
  }

  func setBalance(_ value: Double) {
    lock.lock()
    balance = Float(max(-1, min(1, value)))
    inputEnergy = [0, 0]
    outputEnergy = [0, 0]
    frames = 0
    lock.unlock()
  }

  func diagnostics() -> [String: Any] {
    lock.lock()
    defer { lock.unlock() }
    let divisor = Double(max(1, frames))
    return ["balance": balance, "frames": frames, "channels": format.mChannelsPerFrame,
            "input_rms": inputEnergy.map { sqrt($0 / divisor) },
            "output_rms": outputEnergy.map { sqrt($0 / divisor) }]
  }

  func process(_ buffers: UnsafeMutablePointer<AudioBufferList>, frames count: Int) {
    lock.lock()
    let info = format
    let value = balance
    lock.unlock()
    let channels = Int(info.mChannelsPerFrame)
    guard channels >= 2, info.mFormatFlags & kAudioFormatFlagIsFloat != 0,
          info.mBitsPerChannel == 32 else { return }
    let gains: [Float] = [value > 0 ? 1 - value : 1, value < 0 ? 1 + value : 1]
    var input = [Double](repeating: 0, count: 2)
    var output = input
    let list = UnsafeMutableAudioBufferListPointer(buffers)
    var channelBase = 0
    for buffer in list {
      guard let data = buffer.mData?.assumingMemoryBound(to: Float.self) else { continue }
      let stride = Int(buffer.mNumberChannels)
      guard stride > 0 else { continue }
      let availableFrames = min(count, Int(buffer.mDataByteSize) / MemoryLayout<Float>.size / stride)
      for frame in 0..<availableFrames {
        for channel in 0..<stride {
          let absoluteChannel = channelBase + channel
          guard absoluteChannel < 2 else { continue }
          let index = frame * stride + channel
          let before = data[index]
          let after = before * gains[absoluteChannel]
          data[index] = after
          input[absoluteChannel] += Double(before * before)
          output[absoluteChannel] += Double(after * after)
        }
      }
      channelBase += stride
    }
    lock.lock()
    for channel in 0..<2 {
      inputEnergy[channel] += input[channel]
      outputEnergy[channel] += output[channel]
    }
    frames += Int64(count)
    lock.unlock()
  }
}

func makeBalanceTap(_ processor: BalanceProcessor) throws -> MTAudioProcessingTap {
  let retained = Unmanaged.passRetained(processor)
  var callbacks = MTAudioProcessingTapCallbacks(
    version: kMTAudioProcessingTapCallbacksVersion_0,
    clientInfo: retained.toOpaque(),
    init: { _, info, storage in storage.pointee = info },
    finalize: { tap in
      Unmanaged<BalanceProcessor>.fromOpaque(MTAudioProcessingTapGetStorage(tap)).release()
    },
    prepare: { tap, _, format in
      let state = Unmanaged<BalanceProcessor>.fromOpaque(MTAudioProcessingTapGetStorage(tap)).takeUnretainedValue()
      state.prepare(format.pointee)
    },
    unprepare: { _ in },
    process: { tap, frames, _, buffers, framesOut, flagsOut in
      let status = MTAudioProcessingTapGetSourceAudio(tap, frames, buffers, flagsOut, nil, framesOut)
      guard status == noErr else { framesOut.pointee = 0; return }
      let state = Unmanaged<BalanceProcessor>.fromOpaque(MTAudioProcessingTapGetStorage(tap)).takeUnretainedValue()
      state.process(buffers, frames: Int(framesOut.pointee))
    }
  )
  var result: MTAudioProcessingTap?
  let status = MTAudioProcessingTapCreate(kCFAllocatorDefault, &callbacks,
                                        kMTAudioProcessingTapCreationFlag_PostEffects, &result)
  guard status == noErr, let result = result else {
    retained.release()
    throw NSError(domain: NSOSStatusErrorDomain, code: Int(status))
  }
  return result
}
