package com.voice

import android.content.Context
import android.os.Bundle
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import java.util.Locale
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

/**
 * The phone's own text-to-speech engine. No network, no key, and Telugu where
 * the installed engine ships it.
 *
 * Whether a language is actually installed is a fact about the device, not
 * about this code, so [availableLanguages] asks the engine and the app can
 * show a real answer instead of assuming.
 */
class TtsEngine(
    private val context: Context,
    private val spec: TtsSpec,
) {
    data class Timing(val utteranceId: String, val requestToStartMs: Long, val requestToDoneMs: Long, val completed: Boolean)

    private var tts: TextToSpeech? = null
    private var ready = false
    private val requested = ConcurrentHashMap<String, Long>()
    private val timings = ConcurrentHashMap<String, Timing>()
    private val done = ConcurrentHashMap<String, CountDownLatch>()

    fun init(onReady: (Boolean) -> Unit) {
        tts = TextToSpeech(context) { status ->
            ready = status == TextToSpeech.SUCCESS
            if (ready) {
                tts?.setSpeechRate(spec.rate)
                tts?.setPitch(spec.pitch)
                tts?.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
                    override fun onStart(utteranceId: String) {
                        val t0 = requested[utteranceId] ?: return
                        timings[utteranceId] = Timing(utteranceId, System.currentTimeMillis() - t0, -1L, false)
                    }

                    override fun onDone(utteranceId: String) {
                        val t0 = requested[utteranceId] ?: return
                        val start = timings[utteranceId]?.requestToStartMs ?: -1L
                        timings[utteranceId] = Timing(utteranceId, start, System.currentTimeMillis() - t0, true)
                        done[utteranceId]?.countDown()
                    }

                    @Deprecated("Deprecated in Java")
                    override fun onError(utteranceId: String) {
                        val t0 = requested[utteranceId] ?: return
                        timings[utteranceId] = Timing(utteranceId, -1L, System.currentTimeMillis() - t0, false)
                        done[utteranceId]?.countDown()
                    }
                })
            }
            onReady(ready)
        }
    }

    fun isReady(): Boolean = ready

    /** Languages whose locale this device can actually speak. */
    fun availableLanguages(): List<String> {
        val engine = tts ?: return emptyList()
        val out = ArrayList<String>()
        for ((language, tag) in spec.localeByLanguage) {
            val locale = Locale.forLanguageTag(tag)
            val result = engine.isLanguageAvailable(locale)
            if (result == TextToSpeech.LANG_AVAILABLE ||
                result == TextToSpeech.LANG_COUNTRY_AVAILABLE ||
                result == TextToSpeech.LANG_COUNTRY_VAR_AVAILABLE
            ) {
                out.add(language)
            }
        }
        return out
    }

    /** Speak now, flushing anything queued. Returns the utterance id, or null when not ready. */
    fun speak(text: String, language: String): String? {
        val engine = tts ?: return null
        if (!ready) return null
        val tag = spec.localeByLanguage[language] ?: spec.localeByLanguage["en"] ?: "en-IN"
        val locale = Locale.forLanguageTag(tag)
        val result = engine.setLanguage(locale)
        if (result == TextToSpeech.LANG_MISSING_DATA || result == TextToSpeech.LANG_NOT_SUPPORTED) {
            engine.setLanguage(Locale.forLanguageTag(spec.localeByLanguage["en"] ?: "en-IN"))
        }
        val utteranceId = "voice-" + System.nanoTime()
        requested[utteranceId] = System.currentTimeMillis()
        done[utteranceId] = CountDownLatch(1)
        engine.speak(text, TextToSpeech.QUEUE_FLUSH, Bundle(), utteranceId)
        return utteranceId
    }

    /** Block until the utterance finishes or the timeout expires. For measurement only. */
    fun await(utteranceId: String, timeoutMs: Long): Timing? {
        done[utteranceId]?.await(timeoutMs, TimeUnit.MILLISECONDS)
        return timings[utteranceId]
    }

    fun timing(utteranceId: String): Timing? = timings[utteranceId]

    /**
     * Renders [text] to a wav file instead of the speaker, so a sample of this
     * device's voice can be kept and listened to elsewhere. This is how the
     * phone's own Telugu voice gets judged: the person hears it, not a score.
     */
    fun synthesizeToFile(text: String, language: String, target: java.io.File): Boolean {
        val engine = tts ?: return false
        if (!ready) return false
        val tag = spec.localeByLanguage[language] ?: spec.localeByLanguage["en"] ?: "en-IN"
        val result = engine.setLanguage(Locale.forLanguageTag(tag))
        if (result == TextToSpeech.LANG_MISSING_DATA || result == TextToSpeech.LANG_NOT_SUPPORTED) return false
        target.parentFile?.mkdirs()
        if (target.exists()) target.delete()
        val utteranceId = "voice-file-" + System.nanoTime()
        requested[utteranceId] = System.currentTimeMillis()
        done[utteranceId] = CountDownLatch(1)
        val code = engine.synthesizeToFile(text, Bundle(), target, utteranceId)
        if (code != TextToSpeech.SUCCESS) return false
        done[utteranceId]?.await(15_000L, TimeUnit.MILLISECONDS)
        return target.exists() && target.length() > 0L
    }

    fun stop() {
        tts?.stop()
    }

    fun release() {
        tts?.shutdown()
        tts = null
        ready = false
    }
}
