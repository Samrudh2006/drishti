package app.voiceagent.screen

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class SnapshotBuilderTest {

    private fun leaf(text: String?, role: String = "text", clickable: Boolean = false, visible: Boolean = true) =
        UiNode(ref = "0", role = role, text = text, clickable = clickable, visible = visible)

    @Test
    fun passwordTextNeverEntersTheSnapshot() {
        val root = UiNode(
            ref = "0", role = "window", text = null,
            children = listOf(leaf("hunter2", role = "password"), leaf("Send", clickable = true)),
        )
        val s = SnapshotBuilder.build(root, 1, 100, "pkg")
        val texts = s.texts()
        assertTrue("password text leaked: $texts", texts.none { it.contains("hunter2") })
        assertTrue(texts.contains(SnapshotBuilder.REDACTED))
    }

    @Test
    fun invisibleNodesAreDropped() {
        val root = UiNode(
            ref = "0", role = "window", text = null,
            children = listOf(leaf("hidden", visible = false), leaf("shown")),
        )
        val s = SnapshotBuilder.build(root, 1, 100, "pkg")
        assertEquals(listOf("shown"), s.texts())
    }

    @Test
    fun layoutContainersWithNothingInsideAreDropped() {
        val root = UiNode(
            ref = "0", role = "window", text = null,
            children = listOf(UiNode(ref = "0/0", role = "layout", text = null), leaf("real")),
        )
        val s = SnapshotBuilder.build(root, 1, 100, "pkg")
        assertEquals(1, s.nodes.size)
        assertEquals("real", s.nodes[0].text)
    }

    @Test
    fun nodeBudgetMarksTruncated() {
        val children = (1..600).map { leaf("row $it") }
        val root = UiNode(ref = "0", role = "window", text = null, children = children)
        val s = SnapshotBuilder.build(root, 1, 100, "pkg")
        assertTrue(s.truncated)
        assertTrue(s.nodes.size <= SnapshotBuilder.MAX_NODES)
    }
}
