package app.voiceagent.agent

import app.voiceagent.brain.RecipeMatcher
import app.voiceagent.screen.RectI
import app.voiceagent.screen.Snapshot
import app.voiceagent.screen.UiNode
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * Matcher -> plan -> executor, against a scripted screen. This is a JVM test: it proves the
 * plumbing between the three and that every step's expectation is the one the plan needs. It is not
 * a phone, and nothing here is evidence about a real app's accessibility tree.
 */
class EndToEndJvmTest {

    private val matcher = RecipeMatcher()

    /** A screen that changes only when something is dispatched, exactly like a real one. */
    private class ScriptedScreen(private val states: List<Snapshot>) : ScreenGateway {
        private var index = 0
        private var now = 5_000L
        private var counter = 0L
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

    private fun screen(vararg texts: String, pkg: String? = "pkg", locked: Boolean = false): Snapshot {
        val nodes = texts.mapIndexed { i, t ->
            UiNode(
                ref = "0/$i",
                role = "text",
                text = t,
                bounds = RectI(0, i * 60, 200, i * 60 + 60),
                clickable = true,
            )
        }
        return Snapshot(
            seq = 1,
            takenAtMs = 500,
            foregroundPackage = pkg,
            readable = true,
            nodes = nodes,
            screenOn = !locked,
            keyguardShowing = locked,
        )
    }

    private fun clock(vararg values: Long): () -> Long {
        var i = 0
        return { values.getOrElse(i++) { values.last() } }
    }

    private fun run(phrase: String, states: List<Snapshot>, confirm: Boolean = true): RunResult {
        val match = matcher.match(phrase) ?: error("no match for: $phrase")
        val plan = matcher.planFor(match, phrase)
        val c = clock(*LongArray(plan.steps.size + 2) { 2_000L + it })
        return Executor(confirm = { confirm }, clock = c).run(plan, ScriptedScreen(states))
    }

    @Test
    fun playSongEndToEnd() {
        val r = run(
            "play Kesariya on YouTube Music",
            listOf(
                screen("Home", pkg = "com.google.android.apps.youtube.music"),
                screen("Search", pkg = "com.google.android.apps.youtube.music"),
                screen("Search", pkg = "com.google.android.apps.youtube.music"),
                screen("Kesariya", pkg = "com.google.android.apps.youtube.music"),
                screen("Kesariya", "Now playing", pkg = "com.google.android.apps.youtube.music"),
            ),
        )
        assertTrue(r.spokenAnswer, r.verified)
        assertTrue("answer must name the evidence: ${r.spokenAnswer}", r.spokenAnswer.contains("Kesariya"))
    }

    @Test
    fun sendMessageEndToEndAndItAsksFirst() {
        val r = run(
            "message Amma that I am late",
            listOf(
                screen("Chats", pkg = "com.whatsapp"),
                screen("Search", pkg = "com.whatsapp"),
                screen("Search", pkg = "com.whatsapp"),
                screen("Amma", pkg = "com.whatsapp"),
                screen("Amma", "Type a message", pkg = "com.whatsapp"),
                screen("I am late", "Send", pkg = "com.whatsapp"),
                screen("I am late", pkg = "com.whatsapp"),
            ),
        )
        assertTrue(r.spokenAnswer, r.verified)
        assertEquals("both irreversible steps must be gated", 2, r.plan.steps.count { it.irreversible })
    }

    @Test
    fun sendMessageAbortsWhenTheUserSaysNo() {
        val r = run(
            "message Amma that I am late",
            listOf(
                screen("Chats", pkg = "com.whatsapp"),
                screen("Search", pkg = "com.whatsapp"),
                screen("Search", pkg = "com.whatsapp"),
                screen("Amma", pkg = "com.whatsapp"),
                screen("Amma", "Type a message", pkg = "com.whatsapp"),
                screen("I am late", "Send", pkg = "com.whatsapp"),
                screen("I am late", pkg = "com.whatsapp"),
            ),
            confirm = false,
        )
        assertFalse(r.verified)
        assertEquals("not_confirmed", r.steps.last().verification.reason)
    }

    @Test
    fun setAlarmEndToEnd() {
        val r = run(
            "set an alarm for 7:30",
            listOf(
                screen("Clock", pkg = "com.google.android.deskclock"),
                screen("Alarm", pkg = "com.google.android.deskclock"),
                screen("Alarm", "Add alarm", pkg = "com.google.android.deskclock"),
                screen("OK", "Hour", pkg = "com.google.android.deskclock"),
                screen("7", "OK", pkg = "com.google.android.deskclock"),
                screen("7:30 AM", pkg = "com.google.android.deskclock"),
            ),
        )
        assertTrue(r.spokenAnswer, r.verified)
    }

    @Test
    fun setTimerEndToEnd() {
        val r = run(
            "set a timer for 5 minutes",
            listOf(
                screen("Clock", pkg = "com.google.android.deskclock"),
                screen("Timer", pkg = "com.google.android.deskclock"),
                screen("Timer", pkg = "com.google.android.deskclock"),
                screen("5", "Start", pkg = "com.google.android.deskclock"),
                screen("Pause", "5:00", pkg = "com.google.android.deskclock"),
            ),
        )
        assertTrue(r.spokenAnswer, r.verified)
    }

    @Test
    fun lockPhoneEndToEnd() {
        val r = run(
            "lock chey",
            listOf(screen("Home"), screen("", locked = true)),
        )
        assertTrue(r.spokenAnswer, r.verified)
        assertTrue("locking must be confirm-gated", r.plan.steps.single().irreversible)
    }

    @Test
    fun readScreenHasNoStepsAndThereforeClaimsNothing() {
        val match = matcher.match("what is on my screen")!!
        val plan = matcher.planFor(match, "what is on my screen")
        assertEquals(0, plan.steps.size)
        val r = Executor().run(plan, ScriptedScreen(listOf(screen("Home"))))
        assertFalse("an empty plan must not claim success", r.verified)
    }

    @Test
    fun aStepThatDoesNotLandAbortsTheWholeTask() {
        val r = run(
            "play Kesariya on YouTube Music",
            listOf(
                screen("Home", pkg = "com.google.android.apps.youtube.music"),
                screen("Search", pkg = "com.google.android.apps.youtube.music"),
                screen("Search", pkg = "com.google.android.apps.youtube.music"),
                screen("Kesariya", pkg = "com.google.android.apps.youtube.music"),
                // the app never shows the now-playing bar
                screen("Search results", pkg = "com.google.android.apps.youtube.music"),
            ),
        )
        assertFalse(r.verified)
        assertEquals(4, r.steps.size)
        assertEquals(Verdict.CONTRADICTED, r.steps.last().verification.verdict)
        assertTrue("the answer must name what it saw: ${r.spokenAnswer}", r.spokenAnswer.contains("Stopped at step 4"))
    }
}
