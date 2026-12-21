package com.voice

/**
 * The one seam. Every recogniser in this app implements this interface and is
 * chosen by configuration, never by name in calling code.
 *
 * To replace the shipped model with another one (including a private
 * fine-tune) you add an entry to assets/voice/voice_config.json and point
 * `files` at the new model files. No Kotlin changes.
 */
interface AsrEngine {
    /** Config id, e.g. "dolphin". */
    val id: String

    /** sherpa-onnx model family: dolphin_ctc | whisper | moonshine. */
    val family: String

    /** Languages this engine is routed for, from config. */
    val languages: List<String>

    /** Bytes of the model files on disk, measured. */
    val modelBytes: Long

    /** Load the model and return measured load cost. */
    fun load(): LoadStats

    /** Transcribe one complete utterance. Blocking. */
    fun transcribe(samples: FloatArray, sampleRate: Int, language: String?): AsrResult

    fun release()
}

data class LoadStats(
    val engineId: String,
    val family: String,
    val loadMs: Long,
    val modelBytes: Long,
)

data class AsrResult(
    val text: String,
    val engineId: String,
    val language: String?,
    val audioMs: Long,
    val decodeMs: Long,
) {
    /** Decode time divided by audio duration. Below 1.0 is faster than real time. */
    val realTimeFactor: Double
        get() = if (audioMs <= 0L) 0.0 else decodeMs.toDouble() / audioMs.toDouble()
}
