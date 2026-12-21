package app.voiceagent.agent

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class RunAuthorisationTest {

    private fun plan(irreversibleSteps: Int) = Plan(
        goal = "g", language = "te", packageHint = "com.whatsapp",
        steps = (1..irreversibleSteps).map {
            Step(it, Action.Click(Target(text = "send")), Expect.TextPresent("sent"), irreversible = true)
        },
        source = "test",
    )

    @Test
    fun aPlanWithNoIrreversibleStepNeedsNoConfirmation() {
        val auth = RunAuthorisation()
        assertTrue(auth.authorise(plan(0), null))
    }

    @Test
    fun anIrreversiblePlanWithoutATokenIsRefused() {
        val auth = RunAuthorisation()
        assertFalse(auth.authorise(plan(1), null))
    }

    @Test
    fun oneTapAuthorisesTheWholePlanIncludingTwoIrreversibleSteps() {
        val auth = RunAuthorisation()
        val p = plan(2)
        val token = auth.gate().request(p)!!
        assertTrue(auth.authorise(p, token))
    }

    @Test
    fun theSameTapCannotAuthoriseASecondRun() {
        val auth = RunAuthorisation()
        val p = plan(1)
        val token = auth.gate().request(p)!!
        assertTrue(auth.authorise(p, token))
        assertFalse("a spent token must not run the plan again", auth.authorise(p, token))
    }

    @Test
    fun aTokenFromADifferentPlanIsRefused() {
        val auth = RunAuthorisation()
        val shown = plan(1)
        val other = plan(2)
        val token = auth.gate().request(shown)!!
        assertFalse(auth.authorise(other, token))
    }
}
