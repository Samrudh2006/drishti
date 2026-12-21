package com.voice

import android.content.Context

/**
 * Chooses the voice from configuration. The system engine is the only one in this build: it
 * streams, costs nothing, and - unlike any open model available today - can pronounce the English
 * words he actually says inside Telugu.
 *
 * The ONNX voice path (Coqui VITS for Telugu) is parked in voice-module/pending-onnx along with its
 * onnxruntime dependency. It comes back when the voice model is downloadable from a release asset:
 * shipping 17 MB of native library for a path no model can reach is a cost with no benefit.
 */
object SpeechSynthesizerFactory {
    fun create(context: Context, config: VoiceConfig, store: ModelStore): SpeechSynthesizer =
        SystemSpeechSynthesizer(context, config.tts)
}
