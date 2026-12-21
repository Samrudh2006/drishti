package app.voiceagent.skills

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class SkillTest {

    private val matcher = SkillMatcher()

    @Test
    fun aSkillWithoutAnExpectationIsRefused() {
        val bad = """{"id":"x","phrases":{"en":["do x"]},"steps":[{"action":{"type":"global","name":"back"}}]}"""
        assertTrue(SkillCodec.decode(bad).isFailure)
        val good = """{"id":"x","phrases":{"en":["do x"]},"steps":[{"action":{"type":"global","name":"back"},"expect":{"type":"screen_changed","fromSeq":0}}]}"""
        assertTrue(SkillCodec.decode(good).isSuccess)
    }

    @Test
    fun aSkillWithNoStepsIsRefused() {
        assertTrue(SkillCodec.decode("""{"id":"x","steps":[]}""").isFailure)
        assertTrue(SkillCodec.decode("""{"id":"","steps":[]}""").isFailure)
        assertTrue(SkillCodec.decode("not json").isFailure)
    }

    @Test
    fun everyBuiltInSkillVerifiesItsOwnSteps() {
        for (skill in SkillLibrary.builtIn) {
            assertTrue("${skill.id} has no steps", skill.steps.isNotEmpty())
            for (step in skill.steps) {
                assertNotNull("${skill.id} has a step with no expectation", step.expect)
            }
        }
    }

    @Test
    fun builtInSkillsMatchInFourLanguages() {
        assertNotNull(matcher.match("open Spotify", "en"))
        assertNotNull(matcher.match("Spotify open chey", "teng"))
        assertNotNull(matcher.match("Spotify తెరువు", "te"))
        assertNotNull(matcher.match("Spotify खोलो", "hi"))
        assertNull(matcher.match("make me a sandwich", "en"))
    }

    @Test
    fun aSlotIsFilledFromTheUtterance() {
        val hit = matcher.match("message Amma that I am late", "en")
        assertNotNull(hit)
        assertEquals("send_message", hit!!.skill.id)
        assertEquals("amma", hit.slots["contact"]?.lowercase())
        assertEquals("i am late", hit.slots["text"]?.lowercase())
    }

    @Test
    fun aSkillPlanCarriesItsSourceAndItsExpectations() {
        val hit = matcher.match("open Spotify", "en")!!
        val plan = matcher.planFor(hit, "open Spotify")
        assertEquals("skill:open_app", plan.source)
        assertTrue(plan.steps.isNotEmpty())
        assertTrue(plan.steps.all { it.expect != null })
    }

    @Test
    fun sendingAMessageThroughASkillIsConfirmGated() {
        val hit = matcher.match("message Amma that I am late", "en")!!
        val plan = matcher.planFor(hit, "message Amma that I am late")
        assertTrue("a message must be gated", plan.steps.any { it.irreversible })
    }

    @Test
    fun aSkillSurvivesBeingWrittenAndReadBack() {
        val original = SkillLibrary.builtIn.first { it.id == "open_app" }
        val decoded = SkillCodec.decode(SkillCodec.encode(original)).getOrThrow()
        assertEquals(original.id, decoded.id)
        assertEquals(original.steps.size, decoded.steps.size)
        assertTrue(decoded.phrases.containsKey("te"))
    }

    @Test
    fun aBrokenUserSkillIsReportedRatherThanDropped() {
        val raw = listOf(
            """{"id":"mine","phrases":{"en":["do mine"]},"steps":[{"action":{"type":"global","name":"back"},"expect":{"type":"screen_changed","fromSeq":0}}]}""",
            """{"id":"broken","steps":[{"action":{"type":"global","name":"back"}}]}""",
        )
        val (skills, problems) = SkillLibrary.UserSkills(raw).parse()
        assertEquals(1, skills.size)
        assertEquals(1, problems.size)
        assertFalse(skills.first().builtIn)
    }
}
