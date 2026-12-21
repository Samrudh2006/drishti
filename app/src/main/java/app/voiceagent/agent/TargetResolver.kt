package app.voiceagent.agent

import app.voiceagent.core.Fuzzy
import app.voiceagent.screen.Snapshot
import app.voiceagent.screen.UiNode

data class Resolution(val node: UiNode?, val reason: String, val candidates: Int)

/**
 * Finds the node a target names, on the snapshot that is current right now. Never guesses a
 * coordinate: an unresolved target is a failed step, not a tap at a remembered place.
 */
object TargetResolver {

    fun resolve(target: Target, snapshot: Snapshot): Resolution {
        if (!snapshot.readable) return Resolution(null, "screen_unreadable", 0)
        target.ref?.let { ref ->
            val hit = snapshot.nodes.firstOrNull { it.ref == ref }
            if (hit != null) return Resolution(hit, "ref", 1)
        }
        target.viewId?.let { wanted ->
            val hits = snapshot.nodes.filter { it.viewId != null && idMatches(it.viewId, wanted) }
            if (hits.size > target.index) return Resolution(hits[target.index], "viewId", hits.size)
        }
        target.text?.let { wanted ->
            val hits = snapshot.nodes.filter { n ->
                val t = n.text ?: return@filter false
                when (target.matchMode) {
                    "exact" -> Fuzzy.normalize(t) == Fuzzy.normalize(wanted)
                    "fuzzy" -> Fuzzy.matches(t, wanted)
                    else -> Fuzzy.normalize(t).contains(Fuzzy.normalize(wanted))
                }
            }
            if (hits.size > target.index) return Resolution(hits[target.index], "text:${target.matchMode}", hits.size)
            return Resolution(null, "target_not_found", hits.size)
        }
        return Resolution(null, "target_not_found", 0)
    }

    /** "com.whatsapp:id/send" and "*:id/send" both name the same resource. */
    fun idMatches(actual: String, wanted: String): Boolean {
        if (actual == wanted) return true
        val w = wanted.substringAfter(':')
        val a = actual.substringAfter(':')
        return w == a
    }
}
