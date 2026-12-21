package app.voiceagent.voice

/**
 * Turns a raw transcript into canonical tokens. The transcript is normalised, never the audio, so
 * one matcher serves Telugu, Hindi, English and Tenglish.
 */
class Normalizer(private val lexicon: Lexicon = Lexicon) {

    fun tokens(raw: String): List<String> =
        raw.lowercase()
            .replace(Regex("[\\p{Punct}&&[^:/]]+"), " ")
            .replace(Regex("\\s+"), " ")
            .trim()
            .split(' ')
            .filter { it.isNotEmpty() }
            .map { lexicon.canonical(it) ?: it }

    fun canonical(raw: String): String = tokens(raw).joinToString(" ")

    fun tenglishHitRate(raw: String): Double {
        val toks = raw.lowercase().split(Regex("[\\s,.!?]+")).filter { it.isNotEmpty() }
        if (toks.isEmpty()) return 0.0
        val hits = toks.count { t -> lexicon.canonical(t)?.let { it != t } == true }
        return hits.toDouble() / toks.size
    }
}
