package app.voiceagent.overlay

/**
 * Where the bubble sits on the screen. Pure arithmetic so it can be tested without a device: the
 * window is clamped inside the usable area, and when it is let go it sticks to the nearer edge.
 */
data class BubblePlacement(val x: Int, val y: Int) {

    fun dragged(dx: Int, dy: Int, bounds: BubbleBounds): BubblePlacement =
        BubblePlacement(bounds.clampX(x + dx), bounds.clampY(y + dy))

    /** The nearest side edge, so the bubble never sits in the middle of the screen after a drag. */
    fun snapped(bounds: BubbleBounds): BubblePlacement {
        val toLeft = x
        val toRight = bounds.maxX - x
        val stuckX = if (toLeft <= toRight) bounds.minX else bounds.maxX
        return BubblePlacement(stuckX, bounds.clampY(y))
    }

    companion object {
        fun initial(bounds: BubbleBounds): BubblePlacement =
            BubblePlacement(bounds.maxX, bounds.clampY(bounds.height / 3))
    }
}

/** The area the bubble may occupy, already reduced by the bubble's own size and the screen insets. */
data class BubbleBounds(
    val width: Int,
    val height: Int,
    val size: Int,
    val inset: Int = 0,
) {
    val minX: Int get() = inset
    val maxX: Int get() = (width - size - inset).coerceAtLeast(inset)
    val minY: Int get() = inset
    val maxY: Int get() = (height - size - inset).coerceAtLeast(inset)

    fun clampX(value: Int): Int = value.coerceIn(minX, maxX)
    fun clampY(value: Int): Int = value.coerceIn(minY, maxY)
}
