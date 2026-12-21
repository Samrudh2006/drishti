package app.voiceagent.agent

import app.voiceagent.screen.RectI
import app.voiceagent.screen.Snapshot
import app.voiceagent.screen.UiNode
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ExecutorTest {

    private class FakeGateway(
        var current: Snapshot,
        private val afterDispatch: Snapshot,
        private val acceptsActions: Boolean = true,
        private val advanceOnDispatch: Boolean = true,
        private val adminLockWorks: Boolean = false,
        private val onAdminLock: Snapshot? = null,
    ) : ScreenGateway {
        var dispatches = 0
        var taps = 0
        var settledWithStaleSnapshot = false

        override fun snapshot(): Snapshot = current

        override fun dispatch(action: Action, resolvedRef: String?): Boolean {
            dispatches++
            if (!acceptsActions) return false
            // A real screen read after a dispatch is a new read: newer sequence, newer timestamp.
            current = if (advanceOnDispatch) {
                afterDispatch.copy(seq = 1L + dispatches, takenAtMs = 400L + dispatches)
            } else {
                afterDispatch
            }
            return true
        }

        private var reads = 0

        override fun settle(dispatchedAtMs: Long, dispatchSeq: Long, expect: Expect, deadlineMs: Long): Snapshot {
            // A settle is a new read of the screen, so it is always newer than the dispatch.
            reads += 1
            if (current.takenAtMs <= dispatchedAtMs) settledWithStaleSnapshot = true
            return current.copy(seq = 100L + reads, takenAtMs = current.takenAtMs + reads)
        }

        var adminLocks = 0

        override fun lockWithDeviceAdmin(): Boolean {
            adminLocks++
            if (!adminLockWorks) return false
            onAdminLock?.let { current = it.copy(seq = current.seq + 1, takenAtMs = current.takenAtMs + 5) }
            return true
        }

        override fun tapPoint(x: Int, y: Int): Boolean {
            taps++
            current = current.copy(seq = current.seq + 1, takenAtMs = current.takenAtMs + 1)
            return true
        }
    }

    private var now = 300L
    private val clock: () -> Long = { now++ }

    private fun snap(seq: Long, at: Long, pkg: String?, vararg texts: String): Snapshot = Snapshot(
        seq = seq,
        takenAtMs = at,
        foregroundPackage = pkg,
        readable = true,
        nodes = texts.mapIndexed { i, t ->
            UiNode(ref = "0/$i", role = "text", text = t, bounds = RectI(0, i * 50, 100, i * 50 + 50))
        },
    )

    private fun plan(pkg: String?, vararg steps: Step) = Plan("goal", "en", pkg, steps.toList(), "test")

    @Test
    fun aVerifiedStepPassesAndTheAnswerNamesTheEvidence() {
        val gateway = FakeGateway(snap(1, 100, "pkg", "start"), snap(2, 500, "pkg", "hello"))
        val p = plan("pkg", Step(1, Action.Global("back"), Expect.TextPresent("hello")))
        val r = Executor(clock = clock).run(p, gateway)
        assertTrue(r.verified)
        assertTrue("answer must name the evidence: ${r.spokenAnswer}", r.spokenAnswer.contains("hello"))
    }

    @Test
    fun aContradictedStepStopsTheTaskAndLaterStepsNeverRun() {
        val gateway = FakeGateway(snap(1, 100, "pkg", "start"), snap(2, 500, "pkg", "something else"))
        val p = plan(
            "pkg",
            Step(1, Action.Click(Target(text = "start")), Expect.TextPresent("hello")),
            Step(2, Action.Global("home"), Expect.TextPresent("something else")),
        )
        val r = Executor(clock = clock).run(p, gateway)
        assertFalse(r.verified)
        assertEquals(1, r.steps.size)
        assertEquals(Verdict.CONTRADICTED, r.steps[0].verification.verdict)
        assertEquals(2, r.steps[0].attempts)
        assertEquals(1, gateway.taps)
    }

    @Test
    fun aSnapshotThatWasNotTakenAfterTheDispatchCannotVerify() {
        val gateway = FakeGateway(
            snap(1, 100, "pkg", "start"),
            snap(1, 50, "pkg", "hello"),
            advanceOnDispatch = false,
        )
        val p = plan("pkg", Step(1, Action.Global("back"), Expect.TextPresent("hello")))
        val r = Executor(clock = clock).run(p, gateway)
        assertFalse(r.verified)
        assertEquals(Verdict.UNKNOWN, r.steps[0].verification.verdict)
    }

    @Test
    fun thePackageGuardRefusesToActInTheWrongApp() {
        val gateway = FakeGateway(snap(1, 100, "com.other", "start"), snap(2, 500, "com.other", "hello"))
        val p = plan("com.whatsapp", Step(1, Action.Global("back"), Expect.TextPresent("hello")))
        val r = Executor(clock = clock).run(p, gateway)
        assertFalse(r.verified)
        assertEquals(0, gateway.dispatches)
        assertTrue(r.spokenAnswer.contains("com.other"))
    }

    @Test
    fun anIrreversibleStepWithoutConfirmationDoesNotDispatch() {
        val gateway = FakeGateway(snap(1, 100, "pkg", "start"), snap(2, 500, "pkg", "sent"))
        val p = plan("pkg", Step(1, Action.Global("back"), Expect.TextPresent("sent"), irreversible = true))
        val r = Executor(confirm = { false }, clock = clock).run(p, gateway)
        assertFalse(r.verified)
        assertEquals(0, gateway.dispatches)
        assertEquals("not_confirmed", r.steps[0].verification.reason)
    }

    @Test
    fun lockFallsBackToDeviceAdminOnlyAfterTheFirstPathIsContradicted() {
        val gateway = FakeGateway(
            snap(1, 100, "pkg", "home"),
            snap(2, 500, "pkg", "still here"),
            adminLockWorks = true,
            onAdminLock = Snapshot(seq = 0, takenAtMs = 0, foregroundPackage = null, readable = true, screenOn = false, keyguardShowing = true),
        )
        val p = plan(null, Step(1, Action.Global("lock_screen"), Expect.ScreenOff(), irreversible = true))
        val r = Executor(clock = clock).run(p, gateway)
        assertTrue(r.spokenAnswer, r.verified)
        assertEquals(1, gateway.adminLocks)
        assertEquals(2, r.steps[0].attempts)
    }

    @Test
    fun lockAbortsWhenNeitherPathLocksThePhone() {
        val gateway = FakeGateway(snap(1, 100, "pkg", "home"), snap(2, 500, "pkg", "still here"))
        val p = plan(null, Step(1, Action.Global("lock_screen"), Expect.ScreenOff(), irreversible = true))
        val r = Executor(clock = clock).run(p, gateway)
        assertFalse(r.verified)
        assertEquals(Verdict.CONTRADICTED, r.steps[0].verification.verdict)
        assertTrue("must not claim done: ${r.spokenAnswer}", r.spokenAnswer.startsWith("Stopped at step 1"))
    }

    @Test
    fun anUnreadableScreenStopsRatherThanGuessing() {
        val gateway = FakeGateway(
            snap(1, 100, "pkg", "start"),
            Snapshot.unreadable(2, 500, "secure window"),
        )
        val p = plan("pkg", Step(1, Action.Global("back"), Expect.TextPresent("hello")))
        val r = Executor(clock = clock).run(p, gateway)
        assertFalse(r.verified)
        assertEquals(Verdict.UNKNOWN, r.steps[0].verification.verdict)
    }
}
