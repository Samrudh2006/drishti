package com.voice

/**
 * The single place that maps a configured family to an implementation. Adding
 * a new family means adding a branch here once; swapping a model inside an
 * existing family means editing the config only.
 */
object EngineFactory {
    fun createAsr(spec: EngineSpec, store: ModelStore): AsrEngine = when (spec.family) {
        "dolphin_ctc", "whisper", "moonshine", "nemo_ctc" -> SherpaOnnxAsr(spec, store)
        else -> throw IllegalArgumentException("unknown asr family: ${spec.family}")
    }
}
