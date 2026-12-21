package app.voiceagent.voice

import android.content.Context
import com.voice.ModelMissing
import com.voice.VoiceConfig
import com.voice.VoiceConfigLoader
import com.voice.VoicePipeline

/**
 * The seam between the app and the voice chain. The chain itself is taken as it came; this class
 * only loads its config, answers whether a language is installed, and hands utterances to the app.
 */
class VoiceController(private val context: Context) {

    data class Heard(val text: String, val language: String, val speechEndToTranscriptMs: Long)

    private val config: VoiceConfig? = loadConfig()
    private var pipeline: VoicePipeline? = null

    fun configProblem(): String? = if (config == null) "voice config missing or invalid" else null

    fun isReady(language: String): Boolean = pipeline?.isReady(language) ?: false

    fun offers(): List<ModelOffer> = config?.let { ModelConsent.offers(it) } ?: emptyList()

    /** Is this engine's model actually inside the APK, rather than only named in the config? */
    fun presentInApp(offer: ModelOffer): Boolean = try {
        val cfg = config ?: return false
        val engine = cfg.engines.firstOrNull { it.id == offer.engineId } ?: return false
        val firstFile = engine.files.values.firstOrNull() ?: return false
        context.assets.open("voice/$firstFile").close()
        true
    } catch (t: Throwable) {
        false
    }

    /**
     * Fetch a language's model, but only after a tap. [confirmed] is the tap; without it nothing
     * is fetched and the caller is told so.
     */
    fun download(language: String, confirmed: Boolean, onProgress: (Long) -> Unit = {}): String {
        if (!ModelConsent.mayStart(confirmed)) return "not started: needs a tap"
        val cfg = config ?: return "not started: voice config missing or invalid"
        val p = pipeline ?: VoicePipeline(context, cfg).also { pipeline = it }
        return try {
            val bytes = p.download(language) { progress -> onProgress(progress.bytesDone) }
            "downloaded $language: ${ModelConsent.humanBytes(bytes)}"
        } catch (missing: ModelMissing) {
            "not downloaded: ${ModelConsent.humanBytes(missing.bytes)}"
        } catch (t: Throwable) {
            "download failed: ${t.message}"
        }
    }

    fun prepare(language: String): String {
        val cfg = config ?: return "voice config missing or invalid"
        val p = pipeline ?: VoicePipeline(context, cfg).also { pipeline = it }
        return try {
            p.install()
            p.setLanguage(language)
            p.prepare(language)
            "ready: $language"
        } catch (missing: ModelMissing) {
            "model missing for ${missing.language}: ${missing.bytes} bytes to download"
        } catch (t: Throwable) {
            "voice chain failed to prepare: ${t.message}"
        }
    }

    fun startListening(
        language: String,
        onSpeechStart: () -> Unit,
        onHeard: (Heard) -> Unit,
        onError: (String) -> Unit,
    ) {
        val p = pipeline ?: run { onError("not prepared"); return }
        p.setLanguage(language)
        p.start(object : VoicePipeline.Listener {
            override fun onSpeechStart() = onSpeechStart()
            override fun onUtterance(utterance: VoicePipeline.Utterance) {
                onHeard(Heard(utterance.text, utterance.language, utterance.timings.speechEndToTranscriptMs))
            }
            override fun onError(code: String) = onError(code)
        })
    }

    fun stop() {
        pipeline?.stop()
    }

    fun release() {
        pipeline?.release()
        pipeline = null
    }

    private fun loadConfig(): VoiceConfig? = try {
        val json = context.assets.open("voice/voice_config.json").bufferedReader().use { it.readText() }
        VoiceConfigLoader.parse(json)
    } catch (t: Throwable) {
        null
    }
}
