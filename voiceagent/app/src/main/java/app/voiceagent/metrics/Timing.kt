package app.voiceagent.metrics

/**
 * Latency is measured per segment, because a single end-to-end number hides which part is slow.
 * Nothing here is estimated: a segment with no recorded end is reported as not measured.
 */
class Timing {
    private val starts = LinkedHashMap<String, Long>()
    private val ends = LinkedHashMap<String, Long>()

    fun start(segment: String, atMs: Long = System.currentTimeMillis()) {
        starts[segment] = atMs
    }

    fun end(segment: String, atMs: Long = System.currentTimeMillis()) {
        ends[segment] = atMs
    }

    fun durationMs(segment: String): Long? {
        val s = starts[segment] ?: return null
        val e = ends[segment] ?: return null
        return e - s
    }

    fun report(): Map<String, Long?> = starts.keys.associateWith { durationMs(it) }
}

object Percentiles {
    /** p50/p95 of measured samples. Empty input is null, never zero. */
    fun p50(samples: List<Long>): Long? = percentile(samples, 0.50)
    fun p95(samples: List<Long>): Long? = percentile(samples, 0.95)

    fun percentile(samples: List<Long>, p: Double): Long? {
        if (samples.isEmpty()) return null
        val sorted = samples.sorted()
        val idx = ((sorted.size - 1) * p).toInt().coerceIn(0, sorted.size - 1)
        return sorted[idx]
    }
}
