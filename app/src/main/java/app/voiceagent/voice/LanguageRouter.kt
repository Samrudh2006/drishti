package app.voiceagent.voice

/**
 * Script decides the language; Latin script is English or Tenglish, decided by lexicon hit rate.
 */
class LanguageRouter(private val normalizer: Normalizer = Normalizer()) {

    fun route(transcript: String): String {
        val t = transcript.trim()
        if (t.isEmpty()) return "en"
        if (t.any { it.code in 0x0C00..0x0C7F }) return "te"
        if (t.any { it.code in 0x0900..0x097F }) return "hi"
        return if (normalizer.tenglishHitRate(t) >= 0.3) "teng" else "en"
    }
}
