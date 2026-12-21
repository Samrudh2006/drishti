package app.voiceagent.core

/** Text comparison used by target resolution and by entity matching. No device, no I/O. */
object Fuzzy {
    fun normalize(s: String): String =
        s.lowercase().replace(Regex("[\\p{Punct}]+"), " ").replace(Regex("\\s+"), " ").trim()

    fun editDistance(a: String, b: String): Int {
        if (a == b) return 0
        if (a.isEmpty()) return b.length
        if (b.isEmpty()) return a.length
        var prev = IntArray(b.length + 1) { it }
        var cur = IntArray(b.length + 1)
        for (i in 1..a.length) {
            cur[0] = i
            for (j in 1..b.length) {
                val cost = if (a[i - 1] == b[j - 1]) 0 else 1
                cur[j] = minOf(cur[j - 1] + 1, prev[j] + 1, prev[j - 1] + cost)
            }
            val t = prev; prev = cur; cur = t
        }
        return prev[b.length]
    }

    fun tokenOverlap(a: String, b: String): Double {
        val ta = normalize(a).split(' ').filter { it.isNotEmpty() }.toSet()
        val tb = normalize(b).split(' ').filter { it.isNotEmpty() }.toSet()
        if (ta.isEmpty() || tb.isEmpty()) return 0.0
        return ta.intersect(tb).size.toDouble() / minOf(ta.size, tb.size)
    }

    /** The plan's entity rule: accept at edit distance <= 2 or token overlap >= 0.7. */
    fun matches(candidate: String, spoken: String, maxDistance: Int = 2, minOverlap: Double = 0.7): Boolean {
        val c = normalize(candidate)
        val s = normalize(spoken)
        if (c == s) return true
        if (c.contains(s) || s.contains(c)) return true
        if (editDistance(c, s) <= maxDistance) return true
        return tokenOverlap(c, s) >= minOverlap
    }
}
