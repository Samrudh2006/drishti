package app.voiceagent.agent

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ConfirmGateTest {

    private var now = 1_000L
    private fun gate() = ConfirmGate(clock = { now })

    private fun plan(text: String, irreversible: Boolean = true) = Plan(
        goal = "g", language = "te", packageHint = "com.whatsapp",
        steps = listOf(
            Step(1, Action.Launch("com.whatsapp"), Expect.PackageIs("com.whatsapp")),
            Step(2, Action.SetText(Target(viewId = "*:id/entry"), text), Expect.TextPresent(text), irreversible = irreversible),
        ),
        source = "test",
    )

    @Test
    fun aPlanWithNothingIrreversibleNeedsNoToken() {
        assertNull(gate().request(plan("hello", irreversible = false)))
    }

    @Test
    fun theTokenIsSpentOnce() {
        val g = gate()
        val p = plan("hello")
        val token = g.request(p)!!
        assertTrue(g.approve(token, p))
        assertFalse("a second approve must not work", g.approve(token, p))
    }

    @Test
    fun aTokenForOnePlanCannotAuthoriseAnother() {
        val g = gate()
        val shown = plan("hello")
        val other = plan("goodbye")
        val token = g.request(shown)!!
        assertFalse("confirming a different plan must fail", g.approve(token, other))
        assertTrue("the original plan still works", g.approve(token, shown))
    }

    @Test
    fun aForgedTokenCannotAuthorise() {
        val g = gate()
        val p = plan("hello")
        val real = g.request(p)!!
        val forged = real.copy(fingerprint = g.fingerprint(plan("goodbye")))
        assertFalse(g.approve(forged, p))
    }

    @Test
    fun theTokenExpires() {
        val g = gate()
        val p = plan("hello")
        val token = g.request(p)!!
        now += 16_000
        assertFalse(g.approve(token, p))
    }

    @Test
    fun theSentenceNamesTheTargetAndTheWords() {
        val g = gate()
        val p = plan("I am late")
        val token = g.request(p)!!
        assertTrue(token.sentence, token.sentence.contains("I am late"))
        assertTrue(token.sentence, token.sentence.lowercase().startsWith("confirm"))
    }

    @Test
    fun cancellingMakesTheTokenUnusable() {
        val g = gate()
        val p = plan("hello")
        val token = g.request(p)!!
        g.cancel(token)
        assertFalse(g.approve(token, p))
        assertFalse(g.isPending(token))
    }

    @Test
    fun theFingerprintIsStableAndSensitiveToTheWords() {
        val g = gate()
        assertEquals(g.fingerprint(plan("hello")), g.fingerprint(plan("hello")))
        assertTrue(g.fingerprint(plan("hello")) != g.fingerprint(plan("goodbye")))
    }

    @Test
    fun anIrreversibleStepGetsATokenAndTheSentenceIsNotBlank() {
        val token = gate().request(plan("hello"))
        assertNotNull(token)
        assertTrue(token!!.sentence.isNotBlank())
    }
}
