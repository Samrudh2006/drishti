package com.voice

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test
import java.io.File

/**
 * Tests for the seam itself: the promise that the recogniser behind it can be
 * replaced by configuration, and that the score used to judge a replacement is
 * the same score that chose the model shipped today.
 */
class SeamTest {

    private fun shippedConfigJson(): String {
        val candidates = listOf(
            "src/main/assets/voice/voice_config.json",
            "assets/voice/voice_config.json",
            "../assets/voice/voice_config.json",
        )
        for (path in candidates) {
            val f = File(path)
            if (f.exists()) return f.readText()
        }
        throw IllegalStateException("voice_config.json not found from ${File(".").absolutePath}")
    }

    @Test
    fun shippedConfigIsValid() {
        val config = VoiceConfigLoader.parse(shippedConfigJson())
        assertEquals(emptyList<String>(), config.validate())
        assertEquals(16000, config.sampleRate)
    }

    @Test
    fun routingResolvesEachLanguageToItsEngine() {
        val config = VoiceConfigLoader.parse(shippedConfigJson())
        assertEquals("indicconformer-te", config.engineFor("te")?.id)
        assertEquals("nemo_ctc", config.engineFor("te")?.family)
        assertEquals("indicconformer-hi", config.engineFor("hi")?.id)
        assertEquals("nemo_ctc", config.engineFor("hi")?.family)
        assertEquals("moonshine", config.engineFor("en")?.id)
        assertEquals("indicconformer-te", config.engineFor("teng")?.id)
        assertEquals(null, config.engineFor("fr"))
    }

    /** The whole point of the seam: a different family is a different config, not different code. */
    @Test
    fun swappingTheModelIsConfigOnly() {
        val root = org.json.JSONObject(shippedConfigJson())
        val privateTelugu = org.json.JSONObject()
            .put("id", "private-telugu")
            .put("family", "whisper")
            .put("numThreads", 2)
            .put("languages", org.json.JSONArray().put("te"))
            .put("bundled", true)
            .put(
                "files",
                org.json.JSONObject()
                    .put("encoder", "private/encoder.int8.onnx")
                    .put("decoder", "private/decoder.int8.onnx")
                    .put("tokens", "private/tokens.txt")
            )
        root.getJSONArray("engines").put(privateTelugu)
        root.getJSONObject("routing").put("te", "private-telugu")

        val config = VoiceConfigLoader.parse(root.toString())
        assertEquals(emptyList<String>(), config.validate())
        val engine = config.engineFor("te")
        assertNotNull(engine)
        assertEquals("private-telugu", engine!!.id)
        assertEquals("whisper", engine.family)
        assertEquals("private/encoder.int8.onnx", engine.files["encoder"])
        assertEquals("moonshine", config.engineFor("en")?.id)
    }

    @Test
    fun missingFileRoleIsRejectedAtLoad() {
        val broken = shippedConfigJson().replace(""""tokens": "indicconformer-te/tokens.txt"""", """"unused": "x"""")
        try {
            VoiceConfigLoader.parse(broken)
            fail("a config with a missing tokens file must not load")
        } catch (e: IllegalArgumentException) {
            assertTrue(e.message!!.contains("missing 'tokens' file"))
        }
    }

    @Test
    fun routingToUnknownEngineIsRejectedAtLoad() {
        val broken = shippedConfigJson().replace(""""en": "moonshine"""", """"en": "nope"""")
        try {
            VoiceConfigLoader.parse(broken)
            fail("routing to a missing engine must not load")
        } catch (e: IllegalArgumentException) {
            assertTrue(e.message!!.contains("unknown engine"))
        }
    }

    @Test
    fun unknownFamilyIsRejectedAtLoad() {
        val broken = shippedConfigJson().replace(""""family": "moonshine"""", """"family": "not_a_family"""")
        try {
            VoiceConfigLoader.parse(broken)
            fail("an unknown family must not load")
        } catch (e: IllegalArgumentException) {
            assertTrue(e.message!!.contains("unknown family"))
        }
    }

    /**
     * The recorded measurements from the FLEURS self-test clips. If Cer ever
     * changes, this fails, because a changed instrument silently invalidates
     * every comparison made with it.
     */
    @Test
    fun cerMatchesTheRecordedMeasurements() {
        val file = listOf(
            "src/test/resources/cer-recorded.tsv",
            "test/resources/cer-recorded.tsv",
            "../src/test/resources/cer-recorded.tsv",
        ).map { File(it) }.firstOrNull { it.exists() }
            ?: throw IllegalStateException("cer-recorded.tsv not found from " + File(".").absolutePath)
        var count = 0
        for (line in file.readLines()) {
            if (line.isBlank()) continue
            val parts = line.split("\t")
            if (parts.size < 4) continue
            val score = Cer.score(parts[1], parts[2])
            assertNotNull("no score for " + parts[0], score)
            assertEquals("recorded score for " + parts[0], parts[3].toDouble(), score!!, 0.00005)
            count++
        }
        assertEquals(6, count)
    }

    /** A downloaded engine without a sha256 or a size must not load: the consent screen needs the size. */
    @Test
    fun downloadedEngineNeedsHashAndSize() {
        val root = org.json.JSONObject(shippedConfigJson())
        val engines = root.getJSONArray("engines")
        for (i in 0 until engines.length()) {
            val e = engines.getJSONObject(i)
            if (!e.optBoolean("bundled", true)) {
                e.remove("download")
                try {
                    VoiceConfigLoader.parse(root.toString())
                    fail("a downloaded engine with no download block must not load")
                } catch (ex: IllegalArgumentException) {
                    assertTrue(ex.message!!.contains("download.baseUrl"))
                    return
                }
            }
        }
        fail("the shipped config has no downloaded engine to test")
    }

    @Test
    fun normalisationIgnoresPunctuationAndCase() {
        assertEquals(Cer.normalise("Hello, World!"), Cer.normalise("hello world"))
        assertEquals("", Cer.normalise("  ...  "))
    }
}
