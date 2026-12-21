package app.voiceagent.voice

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class ModelCatalogTest {

    @Test
    fun everyEntryCarriesAHashASizeAndAnUpstreamUrl() {
        for (spec in ModelCatalog.all) {
            assertEquals("${spec.id} must pin a 64-character hash", 64, spec.sha256.length)
            assertTrue("${spec.id} must state a size", spec.bytes > 0)
            assertTrue("${spec.id} must point upstream", spec.url.startsWith("https://"))
            assertTrue("${spec.id} must have a destination", spec.relativePath.isNotBlank())
        }
    }

    @Test
    fun theSpeakerModelMatchesWhatWasDownloadedAndHashed() {
        assertEquals(26_530_589L, ModelCatalog.SPEAKER.bytes)
        assertEquals("ce2c5db3fb2c438f1d58de35577c951bc27ea0d41ef74968de4a480a1a59e39b", ModelCatalog.SPEAKER.sha256)
        assertTrue(ModelCatalog.SPEAKER.url.contains("k2-fsa/sherpa-onnx"))
    }

    @Test
    fun theTeluguModelIsTheOneThatWasMeasured() {
        assertEquals(137_563_720L, ModelCatalog.TELUGU_MODEL.bytes)
        assertEquals("076cce7dfc7103d35776323c29cb13422be914d58018f625c08cbb0471683359", ModelCatalog.TELUGU_MODEL.sha256)
        assertEquals(2_963L, ModelCatalog.TELUGU_TOKENS.bytes)
        assertTrue(ModelCatalog.TELUGU_MODEL.url.startsWith("https://huggingface.co/csndhanasekar/"))
    }

    @Test
    fun theSpeakerModelIsNotTheVoiceModel() {
        assertTrue(ModelCatalog.all.none { it.id.contains("coqui") })
        assertTrue(ModelCatalog.all.none { it.relativePath.contains("coqui") })
    }
}
