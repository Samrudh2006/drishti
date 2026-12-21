package app.voiceagent.voice

import com.voice.VoiceConfigLoader
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * The config that actually ships, checked as it is. If this goes red the app cannot prepare a
 * language at all, so it is a gate rather than a smoke test.
 */
class ShippedConfigTest {

    private fun shipped(): String =
        javaClass.classLoader!!.getResource("voice/voice_config.json")!!.readText()

    @Test
    fun theShippedConfigIsValid() {
        val config = VoiceConfigLoader.parse(shipped())
        assertEquals("problems in the shipped voice config: ${config.validate()}", emptyList<String>(), config.validate())
    }

    @Test
    fun everyRoutedLanguageResolvesToAnEngine() {
        val config = VoiceConfigLoader.parse(shipped())
        for (language in config.routing.keys) {
            assertTrue("no engine for $language", config.engineFor(language) != null)
        }
    }

    @Test
    fun aDownloadedLanguageCarriesAUrlASizeAndAHash() {
        val config = VoiceConfigLoader.parse(shipped())
        for (engine in config.engines.filter { !it.bundled }) {
            assertTrue("${engine.id} has no download url", engine.downloadBaseUrl.isNotBlank())
            assertTrue("${engine.id} has no download size", engine.downloadBytes > 0)
            assertTrue("${engine.id} has no hash", engine.sha256.isNotEmpty())
        }
    }
}
