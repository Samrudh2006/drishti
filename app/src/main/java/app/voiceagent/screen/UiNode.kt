package app.voiceagent.screen

/** Screen rectangle in pixels. */
data class RectI(val left: Int, val top: Int, val right: Int, val bottom: Int) {
    val width: Int get() = right - left
    val height: Int get() = bottom - top
    val centerX: Int get() = left + width / 2
    val centerY: Int get() = top + height / 2
}

/**
 * The plain tree the whole agent works on. Nothing downstream of SnapshotReader touches
 * AccessibilityNodeInfo, so pruning, planning, resolution and verification are pure functions
 * that can be tested on the JVM without a device.
 */
data class UiNode(
    val ref: String,
    val role: String,
    val text: String?,
    val hint: String? = null,
    val viewId: String? = null,
    val packageName: String = "",
    val bounds: RectI = RectI(0, 0, 0, 0),
    val clickable: Boolean = false,
    val editable: Boolean = false,
    val scrollable: Boolean = false,
    val checkable: Boolean = false,
    val checked: Boolean = false,
    val enabled: Boolean = true,
    val visible: Boolean = true,
    val children: List<UiNode> = emptyList(),
) {
    fun flatten(): List<UiNode> = buildList { collect(this) }

    private fun collect(into: MutableList<UiNode>) {
        into.add(this)
        children.forEach { it.collect(into) }
    }
}

/**
 * One read of the screen. [seq] is monotonic and [takenAtMs] is the read time; a snapshot may never
 * be used to verify an action dispatched at or after it.
 */
data class Snapshot(
    val seq: Long,
    val takenAtMs: Long,
    val foregroundPackage: String?,
    val readable: Boolean,
    val truncated: Boolean = false,
    val nodes: List<UiNode> = emptyList(),
    val windowCount: Int = 1,
    val screenOn: Boolean = true,
    val keyguardShowing: Boolean = false,
) {
    fun texts(): List<String> = nodes.mapNotNull { it.text }.filter { it.isNotBlank() }

    companion object {
        fun unreadable(seq: Long, takenAtMs: Long, reason: String) =
            Snapshot(seq = seq, takenAtMs = takenAtMs, foregroundPackage = null, readable = false)
    }
}

/**
 * Turns a raw tree into a snapshot: prunes to what a person could act on, redacts password text,
 * and caps size. Pure, so the rules are unit-tested rather than trusted.
 */
object SnapshotBuilder {
    const val MAX_NODES = 400
    const val MAX_CHARS = 60_000
    const val REDACTED = "[redacted]"

    fun build(
        root: UiNode,
        seq: Long,
        takenAtMs: Long,
        foregroundPackage: String?,
    ): Snapshot {
        val kept = ArrayList<UiNode>(256)
        val capped = prune(root, kept, redact = true)
        var truncated = capped == null
        val flat = kept
        if (flat.size > MAX_NODES) {
            val interactive = flat.filter { it.clickable || it.editable || it.scrollable || it.checkable }
            val rest = flat.filterNot { it in interactive }
            val room = (MAX_NODES - interactive.size).coerceAtLeast(0)
            flat.clear()
            flat.addAll(interactive)
            flat.addAll(rest.take(room))
            truncated = true
        }
        var chars = 0
        val bounded = ArrayList<UiNode>(flat.size)
        for (n in flat) {
            val cost = (n.text?.length ?: 0) + (n.viewId?.length ?: 0) + 40
            if (chars + cost > MAX_CHARS) { truncated = true; break }
            chars += cost
            bounded.add(n)
        }
        return Snapshot(
            seq = seq,
            takenAtMs = takenAtMs,
            foregroundPackage = foregroundPackage,
            readable = true,
            truncated = truncated,
            nodes = bounded,
        )
    }

    /** Returns null when the node budget is exhausted, which marks the snapshot truncated. */
    private fun prune(node: UiNode, into: MutableList<UiNode>, redact: Boolean): Unit? {
        if (!node.visible) return Unit
        if (into.size >= MAX_NODES) return null
        val isPassword = node.role == "password" || node.hint == "password"
        val text = when {
            isPassword && redact -> REDACTED
            else -> node.text
        }
        val self = node.copy(text = text, children = emptyList())
        val childKept = ArrayList<UiNode>(node.children.size)
        var childTruncated = false
        for (child in node.children) {
            val before = childKept.size
            val budget = ArrayList<UiNode>()
            val r = prune(child, budget, redact)
            if (r == null) childTruncated = true
            childKept.addAll(budget)
            if (budget.size == before) { /* nothing kept from this child */ }
        }
        val interesting = self.clickable || self.editable || self.scrollable || self.checkable ||
            !self.text.isNullOrBlank()
        if (interesting) into.add(self)
        into.addAll(childKept)
        return if (childTruncated) null else Unit
    }
}
