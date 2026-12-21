package com.voice

/**
 * The scoring instrument. It is deliberately in this module and not in the
 * benchmark harness, so any candidate model is judged by exactly the same code
 * that judged the model shipped today.
 *
 * Normalisation: lower case, drop everything that is not a letter or digit,
 * then compare characters. Telugu, Devanagari and Latin text all go through
 * the same path, so the number is comparable across languages.
 */
object Cer {

    fun normalise(text: String): String {
        val sb = StringBuilder(text.length)
        for (ch in text.lowercase()) {
            if (ch.isLetterOrDigit()) sb.append(ch)
        }
        return sb.toString()
    }

    fun distance(a: String, b: String): Int {
        if (a.isEmpty()) return b.length
        if (b.isEmpty()) return a.length
        var previous = IntArray(b.length + 1) { it }
        var current = IntArray(b.length + 1)
        for (i in 1..a.length) {
            current[0] = i
            val ca = a[i - 1]
            for (j in 1..b.length) {
                val cost = if (ca == b[j - 1]) 0 else 1
                current[j] = minOf(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + cost)
            }
            val swap = previous
            previous = current
            current = swap
        }
        return previous[b.length]
    }

    /** Character error rate of [hypothesis] against [reference]; null when the reference is empty. */
    fun score(reference: String, hypothesis: String): Double? {
        val ref = normalise(reference)
        if (ref.isEmpty()) return null
        return distance(ref, normalise(hypothesis)).toDouble() / ref.length.toDouble()
    }
}
