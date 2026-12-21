package com.voice

import android.content.res.AssetManager
import com.k2fsa.sherpa.onnx.SileroVadModelConfig
import com.k2fsa.sherpa.onnx.Vad
import com.k2fsa.sherpa.onnx.VadModelConfig

/**
 * Turns a stream of microphone frames into complete speech segments, so the
 * recogniser is only ever handed audio that contains speech.
 */
class VadGate(
    spec: VadSpec,
    modelPath: String,
    sampleRate: Int = 16000,
    assetManager: AssetManager? = null,
) {

    private val vad = Vad(
        assetManager = assetManager,
        config = VadModelConfig(
            sileroVadModelConfig = SileroVadModelConfig(
                model = modelPath,
                threshold = spec.threshold,
                minSilenceDuration = spec.minSilenceMs / 1000f,
                minSpeechDuration = spec.minSpeechMs / 1000f,
                windowSize = spec.windowSize,
                maxSpeechDuration = spec.maxSpeechMs / 1000f,
            ),
            sampleRate = sampleRate,
            numThreads = 1,
            provider = "cpu",
            debug = false,
        ),
    )

    fun accept(frame: FloatArray) = vad.acceptWaveform(frame)

    fun isSpeech(): Boolean = vad.isSpeechDetected()

    /** Completed segments available now. */
    fun take(): List<FloatArray> {
        val out = ArrayList<FloatArray>(2)
        while (!vad.empty()) {
            out.add(vad.front().samples)
            vad.pop()
        }
        return out
    }

    /** Close the segment in progress, for when the user releases the button. */
    fun flush(): List<FloatArray> {
        vad.flush()
        return take()
    }

    fun release() = vad.release()
}
