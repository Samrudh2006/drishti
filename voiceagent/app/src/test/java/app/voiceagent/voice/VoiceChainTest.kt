package app.voiceagent.voice

import app.voiceagent.core.Fuzzy
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class VoiceChainTest {

    private val router = LanguageRouter()
    private val normalizer = Normalizer()

    @Test
    fun scriptDecidesTheLanguage() {
        assertEquals("te", router.route("పాట ప్లే చేయి"))
        assertEquals("hi", router.route("अलार्म लगाओ"))
        assertEquals("en", router.route("play the next song"))
        assertEquals("teng", router.route("Kesariya play cheyyi"))
    }

    @Test
    fun tenglishAndTeluguNormaliseToTheSameTokens() {
        val latin = normalizer.tokens("paata play cheyyi")
        val telugu = normalizer.tokens("పాట ప్లే చేయి")
        assertEquals(latin, telugu)
    }

    @Test
    fun fuzzyEntityMatchingSurvivesOneWordWrong() {
        assertTrue(Fuzzy.matches("Kesariya", "Kesariyaa"))
        assertTrue(Fuzzy.matches("Amma", "Amm"))
        assertFalse(Fuzzy.matches("Amma", "Nanna"))
    }
}
