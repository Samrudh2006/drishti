package app.voiceagent.overlay

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class BubblePlacementTest {

    private val bounds = BubbleBounds(width = 1080, height = 2400, size = 168, inset = 12)

    @Test
    fun startsInsideTheScreen() {
        val start = BubblePlacement.initial(bounds)
        assertEquals(bounds.maxX, start.x)
        assertTrue(start.y in bounds.minY..bounds.maxY)
    }

    @Test
    fun aDragStopsAtTheEdgeInsteadOfLeaving() {
        val moved = BubblePlacement(100, 100).dragged(-10_000, -10_000, bounds)
        assertEquals(bounds.minX, moved.x)
        assertEquals(bounds.minY, moved.y)

        val other = BubblePlacement(100, 100).dragged(10_000, 10_000, bounds)
        assertEquals(bounds.maxX, other.x)
        assertEquals(bounds.maxY, other.y)
    }

    @Test
    fun aDragInsideTheScreenMovesExactly() {
        val moved = BubblePlacement(400, 600).dragged(30, -20, bounds)
        assertEquals(BubblePlacement(430, 580), moved)
    }

    @Test
    fun lettingGoSticksToTheNearerEdge() {
        val nearLeft = BubblePlacement(200, 900).snapped(bounds)
        assertEquals(bounds.minX, nearLeft.x)
        assertEquals(900, nearLeft.y)

        val nearRight = BubblePlacement(800, 900).snapped(bounds)
        assertEquals(bounds.maxX, nearRight.x)
    }

    @Test
    fun aScreenSmallerThanTheBubbleDoesNotBreakIt() {
        val tiny = BubbleBounds(width = 100, height = 100, size = 168, inset = 12)
        val start = BubblePlacement.initial(tiny)
        assertEquals(tiny.minX, start.x)
        assertEquals(tiny.minX, tiny.clampX(-50))
    }
}
