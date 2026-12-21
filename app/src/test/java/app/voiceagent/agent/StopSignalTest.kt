package app.voiceagent.agent

import app.voiceagent.screen.RectI
import app.voiceagent.screen.Snapshot
import app.voiceagent.screen.UiNode
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class StopSignalTest {

    private class FakeGateway(private val states: List<Snapshot>) : ScreenGateway {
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
        goal = "g", language = "en", packageHint = "pkg",
        steps = texts.mapIndexed { i, t -> Step(i + 1, Action.Global("back"), Expect.TextPresent(t)) },
        source = "test",
    )

    @Test
    fun stopBeforeTheFirstStepDoesNothingAndSaysStopped() {
        val stop = StopSignal()
        stop.stop()
        val gateway = FakeGateway(listOf(screen("ok"), screen("ok")))
        val result = Executor(clock = { 1_000L }, shouldStop = { stop.isStopped() }).run(plan("ok", "ok"), gateway)
        assertTrue(result.stopped)
        assertEquals(0, result.steps.size)
        assertEquals("Stopped.", result.spokenAnswer)
        assertFalse(result.verified)
    }

    @Test
    fun stopAfterTheFirstStepLeavesTheRestUndone() {
        // Every step expects the same text, so the only thing that can end this plan early is the stop.
        val gateway = FakeGateway(listOf(screen("ok"), screen("ok"), screen("ok")))
        val result = Executor(clock = { 1_000L }, shouldStop = { false }).run(plan("ok", "ok", "ok"), gateway)
        assertFalse(result.stopped)
        assertEquals("sanity: with no stop, all three run", 3, result.steps.size)

        val stop2 = StopSignal()
        val gateway2 = FakeGateway(listOf(screen("ok"), screen("ok"), screen("ok")))
        var steps = 0
        val stopper = object : ScreenGateway by gateway2 {
            override fun dispatch(action: Action, resolvedRef: String?): Boolean {
                steps++
                if (steps == 1) stop2.stop()
                return gateway2.dispatch(action, resolvedRef)
            }
        }
        val stopped = Executor(clock = { 1_000L }, shouldStop = { stop2.isStopped() }).run(plan("ok", "ok", "ok"), stopper)
        assertTrue(stopped.stopped)
        assertEquals("only the first step may have run", 1, stopped.steps.size)
        assertEquals("Stopped.", stopped.spokenAnswer)
    }

    @Test
    fun stopIsNeverGatedByConfirmation() {
        val stop = StopSignal()
        stop.stop()
        var confirmationsAsked = 0
        val gateway = FakeGateway(listOf(screen("one")))
        val p = Plan(
            goal = "g", language = "en", packageHint = "pkg",
            steps = listOf(Step(1, Action.Global("lock_screen"), Expect.ScreenOff(), irreversible = true)),
            source = "test",
        )
        val result = Executor(
            confirm = { confirmationsAsked++; true },
            clock = { 1_000L },
            shouldStop = { stop.isStopped() },
        ).run(p, gateway)
        assertTrue(result.stopped)
        assertEquals("stopping must not ask for confirmation", 0, confirmationsAsked)
    }

    @Test
    fun theSignalResetsForTheNextTask() {
        val stop = StopSignal()
        stop.stop()
        assertTrue(stop.isStopped())
        stop.reset()
        assertFalse(stop.isStopped())
    }
}
