package com.voice

/**
 * One seam for the voice that talks back, so the app can choose between the
 * phone's own engine and a model we ship without knowing which is which.
 *
 * Two implementations exist:
 *  - [SystemSpeechSynthesizer] wraps the device's TextToSpeech engine: free,
 *    offline, streams while it synthesises, and its Telugu availability is a
 *    fact about the phone that is asked, not assumed.
 *  - [OnnxSpeechSynthesizer] runs the CC-BY-4.0 Coqui Telugu voice through ONNX
 *    Runtime: ours, offline, 58 MB fp16, and Telugu script only.
 */
interface SpeechSynthesizer {
    /** Stable id for logs and the benchmark, e.g. "system" or "onnx-coqui". */
    val id: String

    /** Initialise. [onReady] is called once, on an unspecified thread. */
    fun prepare(onReady: (Boolean) -> Unit)

    /** Languages this synthesizer can actually speak on this device. */
    fun availableLanguages(): List<String>

    /** Speak now, interrupting anything already playing. Returns false when it cannot. */
    fun speak(text: String, language: String): Boolean

    fun stop()

    fun release()
}
