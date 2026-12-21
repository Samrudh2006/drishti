package app.voiceagent.agent

import app.voiceagent.screen.RectI
import app.voiceagent.screen.Snapshot
import app.voiceagent.screen.UiNode
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** A multi-step task is approved as a whole, stopped between steps, and reported honestly. */
class MultiStepTest {

    private class Screen(private val states: List<Snapshot>) : ScreenGateway {
        private var index = 0
        private var counter = 0L
        private var now = 5_000L
        private val current: Snapshot get() = states[index.coerceAtMost(states.size - 1)]

        override fun snapshot(): Snapshot {
            counter += 1
            return current.copy(seq = counter, takenAtMs = now)
        }

        override fun dispatch(action: Action, resolvedRef: String?): Boolean {
            if (index < states.size - 1) index++
            return true
        }

        override fun settle(dispatchedAtMs: Long, dispatchSeq: Long, expect: Expect, deadlineMs: Long): Snapshot {
            now += 100
            counter += 1
            return current.copy(seq = counter, takenAtMs = now)
        }

        override fun tapPoint(x: Int, y: Int): Boolean = true
    }

    private fun screen(text: String) = Snapshot(
        seq = 1, takenAtMs = 500, foregroundPackage = "pkg", readable = true,
        nodes = listOf(UiNode(ref = "0", role = "text", text = text, bounds = RectI(0, 0, 100, 50))),
    )

    private fun plan(vararg texts: String) = Plan(
        goal = "three things", language = "en", packageHint = "pkg",
        steps = texts.mapIndexed { i, t ->
            Step(i + 1, Action.Global("back"), Expect.TextPresent(t), irreversible = i >= 1)
        },
        source = "test",
    )

    @Test
    fun oneApprovalCoversTheWholeMultiStepPlan() {
        val gate = RunAuthorisation()
        val p = plan("a", "b", "c")
        val token = gate.gate().request(p)!!
        assertTrue("two irreversible steps, one approval", gate.authorise(p, token))
    }

    @Test
    fun aMultiStepPlanThatFailsHalfwayReportsWhatRanAndWhatDidNot() {
        // states[0] is the screen before anything; the expect of step N is checked at states[N]
        // "nothing else here" contains no "c", so step 3's expectation genuinely cannot pass
        val gateway = Screen(listOf(screen("start"), screen("a"), screen("b"), screen("nothing else here")))
        val result = Executor(clock = { 1_000L }).run(plan("a", "b", "c"), gateway)
        assertFalse(result.verified)
        val report = result.report()
        assertEquals("done steps: ${report.done}", listOf(1, 2), report.done)
        assertEquals("failed step: ${report.failedStep}", 3, report.failedStep)
        assertEquals("not run: ${report.notRun}", emptyList<Int>(), report.notRun)
        assertFalse(report.stopped)
        assertTrue("reason: ${report.failureReason}", report.failureReason!!.contains("step 3"))
        val spoken = result.spokenSummary()
        assertTrue(spoken, spoken.contains("Done: 1, 2"))
        assertTrue(spoken, spoken.contains("Step 3 ran but did not land"))
    }

    @Test
    fun aStoppedMultiStepPlanSaysStoppedRatherThanFailed() {
        val stop = StopSignal()
        val gateway = Screen(listOf(screen("a"), screen("a"), screen("a")))
        var dispatches = 0
        val stopper = object : ScreenGateway by gateway {
            override fun dispatch(action: Action, resolvedRef: String?): Boolean {
                dispatches++
                if (dispatches == 2) stop.stop()
                return gateway.dispatch(action, resolvedRef)
            }
        }
        val p = Plan(
            goal = "three", language = "en", packageHint = "pkg",
            steps = (1..3).map { Step(it, Action.Global("back"), Expect.TextPresent("a")) },
            source = "test",
        )
        val result = Executor(clock = { 1_000L }, shouldStop = { stop.isStopped() }).run(p, stopper)
        assertTrue(result.stopped)
        val report = result.report()
        assertTrue(report.stopped)
        assertEquals("not run: ${report.notRun}", listOf(3), report.notRun)
        assertEquals("done: ${report.done}", listOf(1, 2), report.done)
        val spoken = result.spokenSummary()
        assertTrue(spoken, spoken.startsWith("Stopped."))
        assertTrue(spoken, spoken.contains("Not done: 3"))
    }

    @Test
    fun aFullyVerifiedMultiStepPlanNamesItsEvidence() {
        val gateway = Screen(listOf(screen("start"), screen("a"), screen("b"), screen("c")))
        val result = Executor(clock = { 1_000L }).run(plan("a", "b", "c"), gateway)
        assertTrue(result.spokenAnswer, result.verified)
        assertTrue(result.report().notRun.isEmpty())
        assertEquals(result.spokenAnswer, result.spokenSummary())
    }
}
