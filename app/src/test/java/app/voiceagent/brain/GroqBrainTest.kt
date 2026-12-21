package app.voiceagent.brain

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class GroqBrainTest {

    @Test
    fun theNetworkBrainIsOffUnlessSwitchedOnAndGivenAKey() {
        assertFalse(BrainSettings().groqUsable)
        assertFalse(BrainSettings(groqEnabled = true).groqUsable)
        assertTrue(BrainSettings(groqEnabled = true, groqApiKey = "k").groqUsable)
    }

    @Test
    fun visionNeedsBothTheSwitchAndTheConsent() {
        val enabledOnly = BrainSettings(groqEnabled = true, groqApiKey = "k", visionEnabled = true)
        assertFalse("vision must not run without consent", enabledOnly.visionUsable)
        val consented = enabledOnly.copy(visionConsent = true)
        assertTrue(consented.visionUsable)
    }

    @Test
    fun theRequestCarriesTheGoalAndTheScreenAsText() {
        val body = GroqBrain(BrainSettings(groqEnabled = true, groqApiKey = "k"))
            .buildRequest("play Kesariya", "te", "Search button, Home tab")
        assertTrue(body.contains("play Kesariya"))
        assertTrue(body.contains("Search button, Home tab"))
        assertTrue(body.contains("json_object"))
    }

    @Test
    fun aPlanWithAStepThatHasNoExpectationIsRefused() {
        val brain = GroqBrain(BrainSettings(groqEnabled = true, groqApiKey = "k"))
        val noExpect = """{"goal":"x","steps":[{"id":1,"action":{"type":"click"}}]}"""
        assertTrue(brain.parsePlan(noExpect) is GroqBrain.Result.Refused)
        val good = """{"goal":"x","steps":[{"id":1,"action":{"type":"click"},"expect":{"type":"text_present","value":"a"}}]}"""
        assertTrue(brain.parsePlan(good) is GroqBrain.Result.Parsed)
        assertTrue(brain.parsePlan("not json") is GroqBrain.Result.Refused)
        assertTrue(brain.parsePlan("""{"refuse":"too vague"}""") is GroqBrain.Result.Refused)
    }
}
