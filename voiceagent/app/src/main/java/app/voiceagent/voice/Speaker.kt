package app.voiceagent.voice

import android.content.Context
import android.speech.tts.TextToSpeech
import java.util.Locale

/**
 * Speech out through the phone's own engine. Free, offline where the engine has the language, and
 * the only voice in this build.
 */
class Speaker(private val context: Context) {

    private var tts: TextToSpeech? = null
    private var ready = false

    fun prepare(onReady: (Boolean) -> Unit) {
        if (tts != null) {
            onReady(ready)
            return
        }
        tts = TextToSpeech(context) { status ->
            ready = status == TextToSpeech.SUCCESS
            onReady(ready)
        }
    }

    fun hasLanguage(tag: String): Boolean {
        val engine = tts ?: return false
        val locale = when (tag) {
            "te" -> Locale("te", "IN")
            "hi" -> Locale("hi", "IN")
            else -> Locale("en", "IN")
        }
        return engine.isLanguageAvailable(locale) >= TextToSpeech.LANG_AVAILABLE
    }

    fun say(text: String, tag: String) {
        val engine = tts ?: return
        if (!ready) return
        val locale = when (tag) {
            "te" -> Locale("te", "IN")
            "hi" -> Locale("hi", "IN")
            else -> Locale("en", "IN")
        }
        engine.language = locale
        engine.speak(text, TextToSpeech.QUEUE_FLUSH, null, "voiceagent")
    }

    fun release() {
        tts?.stop()
        tts?.shutdown()
        tts = null
        ready = false
    }
}
