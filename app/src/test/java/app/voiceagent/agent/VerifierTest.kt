package app.voiceagent.agent

import app.voiceagent.screen.RectI
import app.voiceagent.screen.Snapshot
import app.voiceagent.screen.UiNode
import org.junit.Assert.assertEquals
import org.junit.Test

class VerifierTest {

    private fun node(text: String?, checked: Boolean = false, editable: Boolean = false) = UiNode(
        ref = "0/0",
        role = if (editable) "edit" else "text",
        text = text,
        viewId = "pkg:id/field",
        bounds = RectI(0, 0, 100, 50),
        editable = editable,
        checked = checked,
    )

    private fun snapshot(seq: Long, takenAt: Long, pkg: String?, vararg nodes: UiNode) =
        Snapshot(seq = seq, takenAtMs = takenAt, foregroundPackage = pkg, readable = true, nodes = nodes.toList())

    @Test
    fun freshSnapshotVerifies() {
        val s = snapshot(5, 1_000, "com.whatsapp", node("hello"))
        val v = Verifier.evaluate(Expect.TextPresent("hello"), s, dispatchedAtMs = 900, dispatchSeq = 4)
        assertEquals(Verdict.VERIFIED, v.verdict)
    }

    @Test
    fun staleSnapshotCanNeverVerify() {
        val s = snapshot(4, 800, "com.whatsapp", node("hello"))
        val v = Verifier.evaluate(Expect.TextPresent("hello"), s, dispatchedAtMs = 900, dispatchSeq = 4)
        assertEquals(Verdict.UNKNOWN, v.verdict)
        assertEquals("stale_snapshot", v.reason)
    }

    @Test
    fun sameSeqIsStaleEvenWithNewerClock() {
        val s = snapshot(4, 5_000, "com.whatsapp", node("hello"))
        val v = Verifier.evaluate(Expect.TextPresent("hello"), s, dispatchedAtMs = 900, dispatchSeq = 4)
        assertEquals(Verdict.UNKNOWN, v.verdict)
    }

    @Test
    fun missingTextContradicts() {
        val s = snapshot(5, 1_000, "com.whatsapp", node("bye"))
        val v = Verifier.evaluate(Expect.TextPresent("hello"), s, dispatchedAtMs = 900, dispatchSeq = 4)
        assertEquals(Verdict.CONTRADICTED, v.verdict)
    }

    @Test
    fun unreadableScreenIsUnknownNotDone() {
        val s = Snapshot.unreadable(5, 1_000, "secure")
        val v = Verifier.evaluate(Expect.TextPresent("hello"), s, dispatchedAtMs = 900, dispatchSeq = 4)
        assertEquals(Verdict.UNKNOWN, v.verdict)
    }

    @Test
    fun packageCheck() {
        val s = snapshot(5, 1_000, "com.whatsapp", node("x"))
        assertEquals(Verdict.VERIFIED, Verifier.evaluate(Expect.PackageIs("com.whatsapp"), s, 900, 4).verdict)
        assertEquals(Verdict.CONTRADICTED, Verifier.evaluate(Expect.PackageIs("com.spotify.music"), s, 900, 4).verdict)
    }

    @Test
    fun fieldValueUsesTheTargetResolver() {
        val s = snapshot(5, 1_000, "pkg", node("Kesariya", editable = true))
        val target = Target(text = "Kesariya", matchMode = "fuzzy")
        assertEquals(Verdict.VERIFIED, Verifier.evaluate(Expect.FieldValue(target, "Kesariya"), s, 900, 4).verdict)
        assertEquals(Verdict.CONTRADICTED, Verifier.evaluate(Expect.FieldValue(target, "Believer"), s, 900, 4).verdict)
    }

    @Test
    fun toggleStateReadsTheNodeNotTheAction() {
        val on = snapshot(5, 1_000, "pkg", node("Alarm 7:30 AM", checked = true))
        val target = Target(text = "Alarm", matchMode = "contains")
        assertEquals(Verdict.VERIFIED, Verifier.evaluate(Expect.ToggleState(target, true), on, 900, 4).verdict)
        assertEquals(Verdict.CONTRADICTED, Verifier.evaluate(Expect.ToggleState(target, false), on, 900, 4).verdict)
    }

    @Test
    fun missingTargetContradictsRatherThanGuessing() {
        val s = snapshot(5, 1_000, "pkg", node("other"))
        val v = Verifier.evaluate(Expect.FieldValue(Target(text = "Search"), "x"), s, 900, 4)
        assertEquals(Verdict.CONTRADICTED, v.verdict)
        assertEquals("field_not_found", v.reason)
    }

    @Test
    fun lockIsVerifiedByScreenStateNotByTheCall() {
        val locked = Snapshot(seq = 5, takenAtMs = 1_000, foregroundPackage = null, readable = true, screenOn = false, keyguardShowing = true)
        assertEquals(Verdict.VERIFIED, Verifier.evaluate(Expect.ScreenOff(), locked, 900, 4).verdict)
        val stillOn = Snapshot(seq = 5, takenAtMs = 1_000, foregroundPackage = "pkg", readable = true, screenOn = true, keyguardShowing = false)
        assertEquals(Verdict.CONTRADICTED, Verifier.evaluate(Expect.ScreenOff(), stillOn, 900, 4).verdict)
    }

    @Test
    fun screenChangedNeedsANewerSequence() {
        val s = snapshot(9, 1_000, "pkg", node("x"))
        assertEquals(Verdict.VERIFIED, Verifier.evaluate(Expect.ScreenChanged(5), s, 900, 4).verdict)
        assertEquals(Verdict.CONTRADICTED, Verifier.evaluate(Expect.ScreenChanged(9), s, 900, 4).verdict)
    }
}
