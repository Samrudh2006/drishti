package com.voice

import com.k2fsa.sherpa.onnx.FeatureConfig
import com.k2fsa.sherpa.onnx.OfflineDolphinModelConfig
import com.k2fsa.sherpa.onnx.OfflineModelConfig
import com.k2fsa.sherpa.onnx.OfflineMoonshineModelConfig
import com.k2fsa.sherpa.onnx.OfflineNemoEncDecCtcModelConfig
import com.k2fsa.sherpa.onnx.OfflineRecognizer
import com.k2fsa.sherpa.onnx.OfflineRecognizerConfig
import com.k2fsa.sherpa.onnx.OfflineWhisperModelConfig

/**
 * The one implementation of [AsrEngine] behind the seam. It builds a
 * sherpa-onnx recogniser from an [EngineSpec], so the model family and the
 * file paths are configuration rather than code.
 *
 * One recogniser is cached per language because a whisper-family recogniser
 * carries the language token in its config; dolphin and moonshine ignore the
 * language and share a single instance.
 */
class SherpaOnnxAsr(
    private val spec: EngineSpec,
    private val store: ModelStore,
) : AsrEngine {

    override val id: String = spec.id
    override val family: String = spec.family
    override val languages: List<String> = spec.languages

    private val recognizers = HashMap<String, OfflineRecognizer>()
    private var loadedBytes = 0L

    override val modelBytes: Long
        get() = loadedBytes

    override fun load(): LoadStats {
        val started = System.currentTimeMillis()
        loadedBytes = spec.files.values.sumOf { store.sizeOf(spec, it).coerceAtLeast(0L) }
        recognizer(spec.languages.firstOrNull())
        return LoadStats(id, family, System.currentTimeMillis() - started, loadedBytes)
    }

    private fun path(role: String): String {
        val rel = spec.files[role] ?: throw IllegalArgumentException("engine $id has no '$role' file")
        return store.pathFor(spec, rel)
    }

    private fun recognizer(language: String?): OfflineRecognizer {
        val key = if (family == "whisper") (language ?: "en") else "default"
        recognizers[key]?.let { return it }

        val model = OfflineModelConfig(
            numThreads = spec.numThreads,
            debug = false,
            provider = "cpu",
            tokens = path("tokens"),
        )
        when (family) {
            "dolphin_ctc" -> model.dolphin = OfflineDolphinModelConfig(model = path("model"))
            "nemo_ctc" -> model.nemo = OfflineNemoEncDecCtcModelConfig(model = path("model"))
            "moonshine" -> model.moonshine = OfflineMoonshineModelConfig(
                preprocessor = path("preprocessor"),
                encoder = path("encoder"),
                uncachedDecoder = path("uncachedDecoder"),
                cachedDecoder = path("cachedDecoder"),
                mergedDecoder = "",
            )
            "whisper" -> model.whisper = OfflineWhisperModelConfig(
                encoder = path("encoder"),
                decoder = path("decoder"),
                language = key,
                task = "transcribe",
            )
            else -> throw IllegalArgumentException("unknown asr family: $family")
        }

        val config = OfflineRecognizerConfig(
            featConfig = FeatureConfig(sampleRate = 16000, featureDim = 80),
            modelConfig = model,
            decodingMethod = "greedy_search",
        )
        val created = OfflineRecognizer(assetManager = store.assetManagerFor(spec), config = config)
        recognizers[key] = created
        return created
    }

    override fun transcribe(samples: FloatArray, sampleRate: Int, language: String?): AsrResult {
        val rec = recognizer(language)
        val stream = rec.createStream()
        val audioMs = samples.size.toLong() * 1000L / sampleRate.toLong()
        try {
            stream.acceptWaveform(samples, sampleRate)
            val t0 = System.nanoTime()
            rec.decode(stream)
            val decodeMs = (System.nanoTime() - t0) / 1_000_000L
            val text = rec.getResult(stream).text.trim()
            return AsrResult(text, id, language, audioMs, decodeMs)
        } finally {
            stream.release()
        }
    }

    override fun release() {
        for (r in recognizers.values) r.release()
        recognizers.clear()
    }
}
