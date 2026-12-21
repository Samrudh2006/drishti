package app.voiceagent.voice

import com.voice.EngineSpec
import com.voice.TtsSpec
import com.voice.VadSpec
import com.voice.VoiceConfig
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ModelConsentTest {

    private fun config() = VoiceConfig(
        version = "1",
        sampleRate = 16_000,
        engines = listOf(
            EngineSpec(
                id = "te-nemo", family = "nemo_ctc", languages = listOf("te"),
                files = mapOf("model" to "te.onnx"), numThreads = 4, bundled = true,
                downloadBytes = 137_600_000,
            ),
            EngineSpec(
                id = "en-moon", family = "moonshine", languages = listOf("en"),
                files = mapOf("model" to "en.onnx"), numThreads = 4, bundled = true,
                downloadBytes = 124_000_000,
            ),
            EngineSpec(
                id = "hi-nemo", family = "nemo_ctc", languages = listOf("hi"),
                files = mapOf("model" to "hi.onnx"), numThreads = 4, bundled = false,
                downloadBaseUrl = "https://example.invalid/", sha256 = mapOf("model" to "abc"),
                downloadBytes = 137_500_000,
            ),
        ),
        routing = mapOf("te" to "te-nemo", "en" to "en-moon", "hi" to "hi-nemo"),
        vad = VadSpec("silero.onnx", 0.5f, 700, 100, 12_000, 512),
        tts = TtsSpec(mapOf("te" to "te-IN"), 1.0f, 1.0f),
    )

    @Test
    fun everyRoutedLanguageGetsARowWithItsSizeAndLicence() {
        val offers = ModelConsent.offers(config())
        assertEquals(3, offers.size)
        assertEquals(listOf("en", "hi", "te"), offers.map { it.language })
        val te = offers.first { it.language == "te" }
        assertEquals("MIT (IndicConformer)", te.licence)
        assertTrue(te.bundled)
        assertEquals("138 MB", ModelConsent.humanBytes(te.bytes))
    }

    @Test
    fun onlyTheUnbundledLanguageCostsADownload() {
        val downloads = ModelConsent.toDownload(ModelConsent.offers(config()))
        assertEquals(1, downloads.size)
        assertEquals("hi", downloads.single().language)
        assertEquals("138 MB", ModelConsent.humanBytes(downloads.single().bytes))
    }

    @Test
    fun nothingDownloadsWithoutATap() {
        assertFalse(ModelConsent.mayStart(confirmed = false))
        assertTrue(ModelConsent.mayStart(confirmed = true))
    }

    @Test
    fun theSystemVoiceIsTheDefaultAndTheCoquiRowStatesItsCost() {
        val voices = ModelConsent.voices()
        assertEquals(2, voices.size)
        val system = voices.first { it.id == "system" }
        val coqui = voices.first { it.id == "onnx-coqui" }
        assertTrue("the system engine must be the default", system.recommended)
        assertEquals(0L, system.bytes)
        assertFalse(coqui.recommended)
        assertEquals(58_015_926L, coqui.bytes)
        assertEquals("Telugu voice: Coqui VITS (SYSPIN), CC BY 4.0", coqui.licence)
        assertEquals("58 MB", ModelConsent.humanBytes(coqui.bytes))
        assertTrue("the English limitation must be shown", coqui.limitation!!.contains("English"))
    }

    @Test
    fun aModelThatIsInTheAppSaysSoAndAMissingOneDoesNotPretend() {
        val offers = ModelConsent.offers(config())
        val te = offers.first { it.language == "te" }
        assertTrue(ModelConsent.asrRowText(te, presentInApp = true).contains("in the app already"))
        assertTrue(ModelConsent.asrRowText(te, presentInApp = false).contains("not in this build yet"))
        val hi = offers.first { it.language == "hi" }
        assertTrue(ModelConsent.asrRowText(hi, presentInApp = false).contains("download"))
    }

    @Test
    fun theCoquiRowSaysItIsADownloadAndNotSomethingAlreadyPaidFor() {
        val coqui = ModelConsent.voices().first { it.id == "onnx-coqui" }
        val text = ModelConsent.voiceRowText(coqui)
        assertTrue(text, text.contains("download, not on the phone yet"))
        assertFalse(text, text.contains("already included"))
        assertTrue(text, text.contains("58 MB"))
        assertTrue(text, text.contains("cannot pronounce English words"))
        val system = ModelConsent.voices().first { it.id == "system" }
        assertTrue(ModelConsent.voiceRowText(system).contains("0 MB"))
    }

    @Test
    fun anUnrecordedLicenceIsSaidToBeUnknownRatherThanGuessed() {
        val cfg = config().copy(
            engines = config().engines.map {
                if (it.family == "nemo_ctc") it.copy(family = "mystery_family") else it
            },
        )
        assertTrue(ModelConsent.offers(cfg).all { it.licence == "unknown" || it.family != "mystery_family" })
        assertTrue(ModelConsent.offers(cfg).filter { it.family == "mystery_family" }.all { it.licence == "unknown" })
    }
}
