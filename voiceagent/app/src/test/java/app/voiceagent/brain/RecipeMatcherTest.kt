package app.voiceagent.brain

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class RecipeMatcherTest {

    private val matcher = RecipeMatcher()

    private fun recipeOf(utterance: String): String? = matcher.match(utterance)?.recipeId

    @Test
    fun playSongInFourLanguages() {
        val cases = mapOf(
            "play Kesariya" to "Kesariya",
            "play Kesariya on YouTube Music" to "Kesariya",
            "Kesariya play cheyyi" to "Kesariya",
            "youtube music lo Kesariya play cheyyi" to "Kesariya",
            "Kesariya song play chey" to "Kesariya",
            "పాట ప్లే చేయి కేసరియా" to "కేసరియా",
            "बजाओ केसरिया" to "केसरिया",
            "play Tum Hi Ho" to "Tum Hi Ho",
            "spotify lo Tum Hi Ho play chey" to "Tum Hi Ho",
            "youtube music lo Believer play cheyyi" to "Believer",
        )
        for ((utterance, song) in cases) {
            val m = matcher.match(utterance)
            assertNotNull("no match: $utterance", m)
            assertEquals("recipe for: $utterance", "play_song", m!!.recipeId)
            assertEquals("song for: $utterance", song.lowercase(), m.slots["song"]?.lowercase())
        }
    }

    @Test
    fun sendMessageInFourLanguages() {
        val cases = listOf(
            "message Amma that I am late" to ("Amma" to "I am late"),
            "send a message to Ravi saying I will call later" to ("Ravi" to "I will call later"),
            "Amma ki message pampu, late avutha" to ("Amma" to "late avutha"),
            "Ravi ki msg pampu, call chestanu" to ("Ravi" to "call chestanu"),
            "अम्मा को मेसेज भेजो, मैं लेट हूं" to ("अम्मा" to "मैं लेट हूं"),
            "అమ్మకి మెసేజ్ పంపు, ఆలస్యం అవుతుంది" to ("అమ్మ" to "ఆలస్యం అవుతుంది"),
            "send Amma a message that I am late" to ("Amma" to "I am late"),
            "message to Nanna saying I reached" to ("Nanna" to "I reached"),
        )
        for ((utterance, expected) in cases) {
            val m = matcher.match(utterance)
            assertNotNull("no match: $utterance", m)
            assertEquals("recipe for: $utterance", "send_message", m!!.recipeId)
            assertEquals("contact for: $utterance", expected.first.lowercase(), m.slots["contact"]?.lowercase())
            assertEquals("text for: $utterance", expected.second.lowercase(), m.slots["text"]?.lowercase())
        }
    }

    @Test
    fun alarmAndTimer() {
        val alarm = matcher.match("set an alarm for 7:30")
        assertEquals("set_alarm", alarm?.recipeId)
        assertEquals("7:30 AM", alarm?.slots?.get("time"))

        val alarmHindi = matcher.match("अलार्म लगाओ 6:15")
        assertEquals("set_alarm", alarmHindi?.recipeId)
        assertEquals("6:15 AM", alarmHindi?.slots?.get("time"))

        val alarmTelugu = matcher.match("6:15 ki alarm pettu")
        assertEquals("set_alarm", alarmTelugu?.recipeId)

        val timer = matcher.match("set a timer for 5 minutes")
        assertEquals("set_timer", timer?.recipeId)
        assertEquals("5", timer?.slots?.get("duration"))

        val timerTelugu = matcher.match("10 నిమిషాలు టైమర్ పెట్టు")
        assertEquals("set_timer", timerTelugu?.recipeId)
        assertEquals("10", timerTelugu?.slots?.get("duration"))

        val timerHindi = matcher.match("टाइमर 12 मिनट लगाओ")
        assertEquals("set_timer", timerHindi?.recipeId)
    }

    @Test
    fun readScreenInFourLanguages() {
        for (u in listOf(
            "what is on my screen",
            "read this screen",
            "screen lo enti undi",
            "enti undi screen lo",
            "स्क्रीन पर क्या है",
        )) {
            assertEquals("recipe for: $u", "read_screen", recipeOf(u))
        }
    }

    @Test
    fun lockPhoneInFourLanguages() {
        for (u in listOf(
            "lock the phone",
            "lock chey",
            "phone lock cheyyi",
            "screen off",
            "ఫోన్ లాక్ చేయి",
            "फोन लॉक करो",
        )) {
            val m = matcher.match(u)
            assertNotNull("no match: $u", m)
            assertEquals("recipe for: $u", "lock_phone", m!!.recipeId)
        }
        val plan = matcher.planFor(matcher.match("lock chey")!!, "lock chey")
        assertEquals(1, plan.steps.size)
        assertTrue("locking must be confirm-gated", plan.steps[0].irreversible)
    }

    @Test
    fun unknownGoesToTheModel() {
        assertNull(matcher.match("book me a cab to the airport"))
        assertNull(matcher.match(""))
        assertNull(matcher.match("   "))
    }

    @Test
    fun messageWithoutAContactDoesNotMatch() {
        assertNull(matcher.match("send a message"))
    }

    @Test
    fun planCarriesAnExpectationOnEveryStep() {
        val m = matcher.match("play Kesariya")!!
        val plan = matcher.planFor(m, "play Kesariya")
        assertEquals("recipe:play_song", plan.source)
        assertEquals(4, plan.steps.size)
        assertEquals(Packages.YOUTUBE_MUSIC, plan.packageHint)
        for (step in plan.steps) {
            assertNotNull("step ${step.id} has no expectation", step.expect)
        }
    }

    @Test
    fun sendMessageMarksTheIrreversibleSteps() {
        val m = matcher.match("message Amma that I am late")!!
        val plan = matcher.planFor(m, "message Amma that I am late")
        val irreversible = plan.steps.filter { it.irreversible }.map { it.id }
        assertEquals(listOf(5, 6), irreversible)
    }
}
