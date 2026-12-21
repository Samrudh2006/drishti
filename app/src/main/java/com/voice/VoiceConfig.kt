package com.voice

import android.content.Context
import org.json.JSONObject

/**
 * One recogniser entry. `files` maps a role name to a path relative to the
 * model root. Roles per family:
 *   dolphin_ctc : model, tokens
 *   whisper     : encoder, decoder, tokens
 *   moonshine   : preprocessor, encoder, uncachedDecoder, cachedDecoder, tokens
 */
data class EngineSpec(
    val id: String,
    val family: String,
    val languages: List<String>,
    val files: Map<String, String>,
    val numThreads: Int,
    /** false means the app carries no bytes for this engine and fetches it on consent. */
    val bundled: Boolean = true,
    /** Where to fetch the files when [bundled] is false. */
    val downloadBaseUrl: String = "",
    /** role -> sha256, required for a downloaded engine. */
    val sha256: Map<String, String> = emptyMap(),
    /** Total bytes the download will cost, shown to the person before it starts. */
    val downloadBytes: Long = 0L,
)

data class VadSpec(
    val model: String,
    val threshold: Float,
    val minSilenceMs: Int,
    val minSpeechMs: Int,
    val maxSpeechMs: Int,
    val windowSize: Int,
)

data class TtsSpec(
    val localeByLanguage: Map<String, String>,
    val rate: Float,
    val pitch: Float,
    /** "system" (default) or "onnx-coqui". */
    val engine: String = ENGINE_SYSTEM,
    /** For the onnx-coqui engine: model file and vocabulary, relative to the model root. */
    val onnxModel: String = "",
    val onnxVocab: String = "",
    val onnxBlankId: Int = 83,
) {
    companion object {
        const val ENGINE_SYSTEM = "system"
        const val ENGINE_ONNX_COQUI = "onnx-coqui"
    }
}

data class VoiceConfig(
    val version: String,
    val sampleRate: Int,
    val engines: List<EngineSpec>,
    val routing: Map<String, String>,
    val vad: VadSpec,
    val tts: TtsSpec,
) {
    /**
     * Problems that would otherwise surface as a crash on the first utterance.
     * An empty list means the config can be handed to [EngineFactory].
     */
    fun validate(): List<String> {
        val problems = ArrayList<String>()
        if (sampleRate <= 0) problems.add("sampleRate must be positive")
        if (vad.model.isBlank()) problems.add("vad.model is empty")
        if (engines.isEmpty()) problems.add("no engines configured")
        for (e in engines) {
            val required = when (e.family) {
                "dolphin_ctc", "nemo_ctc" -> listOf("model", "tokens")
                "moonshine" -> listOf("preprocessor", "encoder", "uncachedDecoder", "cachedDecoder", "tokens")
                "whisper" -> listOf("encoder", "decoder", "tokens")
                else -> {
                    problems.add("engine ${e.id}: unknown family ${e.family}")
                    emptyList()
                }
            }
            for (role in required) {
                if (e.files[role].isNullOrBlank()) problems.add("engine ${e.id}: missing '$role' file")
            }
            if (e.languages.isEmpty()) problems.add("engine ${e.id}: no languages")
            if (!e.bundled) {
                if (e.downloadBaseUrl.isBlank()) problems.add("engine ${e.id}: downloaded but no download.baseUrl")
                if (e.downloadBytes <= 0L) problems.add("engine ${e.id}: downloaded but no download.totalBytes")
                for (role in e.files.keys) {
                    if (e.sha256[role].isNullOrBlank()) problems.add("engine ${e.id}: no sha256 for '$role'")
                }
            }
        }
        if (tts.engine == TtsSpec.ENGINE_ONNX_COQUI) {
            if (tts.onnxModel.isBlank()) problems.add("tts.onnxModel is empty for engine ${tts.engine}")
            if (tts.onnxVocab.isBlank()) problems.add("tts.onnxVocab is empty for engine ${tts.engine}")
        } else if (tts.engine != TtsSpec.ENGINE_SYSTEM) {
            problems.add("tts.engine '${tts.engine}' is not one of system, onnx-coqui")
        }
        for ((language, id) in routing) {
            if (engines.none { it.id == id }) problems.add("routing '$language' points at unknown engine '$id'")
        }
        return problems
    }

    /** The engine configured for a language, or null when the config has none. */
    fun engineFor(language: String?): EngineSpec? {
        val id = routing[language ?: ""] ?: return null
        return engines.firstOrNull { it.id == id }
    }
}

object VoiceConfigLoader {

    fun parse(json: String): VoiceConfig {
        val root = JSONObject(json)
        val engines = ArrayList<EngineSpec>()
        val arr = root.optJSONArray("engines") ?: throw IllegalArgumentException("config has no engines")
        for (i in 0 until arr.length()) {
            val o = arr.getJSONObject(i)
            val filesObj = o.optJSONObject("files") ?: JSONObject()
            val files = HashMap<String, String>()
            val keys = filesObj.keys()
            while (keys.hasNext()) {
                val k = keys.next()
                files[k] = filesObj.getString(k)
            }
            val langs = ArrayList<String>()
            val la = o.optJSONArray("languages") ?: continue
            for (j in 0 until la.length()) langs.add(la.getString(j))
            val hashes = HashMap<String, String>()
            var baseUrl = ""
            var downloadBytes = 0L
            o.optJSONObject("download")?.let { d ->
                baseUrl = d.optString("baseUrl", "")
                downloadBytes = d.optLong("totalBytes", 0L)
                d.optJSONObject("sha256")?.let { h ->
                    val hk = h.keys()
                    while (hk.hasNext()) {
                        val k = hk.next()
                        hashes[k] = h.getString(k)
                    }
                }
            }
            engines.add(
                EngineSpec(
                    id = o.getString("id"),
                    family = o.getString("family"),
                    languages = langs,
                    files = files,
                    numThreads = o.optInt("numThreads", 2),
                    bundled = o.optBoolean("bundled", true),
                    downloadBaseUrl = baseUrl,
                    sha256 = hashes,
                    downloadBytes = downloadBytes,
                )
            )
        }
        val routing = HashMap<String, String>()
        root.optJSONObject("routing")?.let { r ->
            val keys = r.keys()
            while (keys.hasNext()) {
                val k = keys.next()
                routing[k] = r.getString(k)
            }
        }
        val v = root.optJSONObject("vad") ?: JSONObject()
        val vad = VadSpec(
            model = v.optString("model", "silero_vad.onnx"),
            threshold = v.optDouble("threshold", 0.5).toFloat(),
            minSilenceMs = v.optInt("minSilenceMs", 300),
            minSpeechMs = v.optInt("minSpeechMs", 200),
            maxSpeechMs = v.optInt("maxSpeechMs", 15000),
            windowSize = v.optInt("windowSize", 512),
        )
        val t = root.optJSONObject("tts") ?: JSONObject()
        val locales = HashMap<String, String>()
        t.optJSONObject("localeByLanguage")?.let { l ->
            val keys = l.keys()
            while (keys.hasNext()) {
                val k = keys.next()
                locales[k] = l.getString(k)
            }
        }
        val tts = TtsSpec(
            localeByLanguage = locales,
            rate = t.optDouble("rate", 1.0).toFloat(),
            pitch = t.optDouble("pitch", 1.0).toFloat(),
            engine = t.optString("engine", TtsSpec.ENGINE_SYSTEM),
            onnxModel = t.optString("onnxModel", ""),
            onnxVocab = t.optString("onnxVocab", ""),
            onnxBlankId = t.optInt("onnxBlankId", 83),
        )
        val config = VoiceConfig(
            version = root.optString("version", "0"),
            sampleRate = root.optInt("sampleRate", 16000),
            engines = engines,
            routing = routing,
            vad = vad,
            tts = tts,
        )
        val problems = config.validate()
        require(problems.isEmpty()) { "invalid voice config: " + problems.joinToString("; ") }
        return config
    }

    fun fromAssets(context: Context, path: String = "voice/voice_config.json"): VoiceConfig {
        val text = context.assets.open(path).bufferedReader().use { it.readText() }
        return parse(text)
    }
}
