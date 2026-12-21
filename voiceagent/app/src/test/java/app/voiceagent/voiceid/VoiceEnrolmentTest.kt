package app.voiceagent.voiceid

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class VoiceEnrolmentTest {

    private class FakeEmbedder(private val vector: FloatArray?, private val perClip: List<FloatArray>? = null) : SpeakerEmbedder {
        var calls = 0
        override fun embed(samples: FloatArray, sampleRate: Int): Embedding? {
            val v = perClip?.getOrNull(calls) ?: vector
            calls++
            return v?.let { Embedding(it) }
        }
        override fun release() {}
    }

    private class MemoryStore : EnrolmentStore {
        var profile: VoiceProfile? = null
        var settings = VoiceIdSettings()
        override fun loadProfile() = profile
        override fun saveProfile(profile: VoiceProfile) { this.profile = profile }
        override fun loadSettings() = settings
        override fun saveSettings(settings: VoiceIdSettings) { this.settings = settings }
        override fun clear() { profile = null }
    }

    private fun clip() = VoiceEnrolment.Clip(FloatArray(320) { 0.1f })
    private fun vec(a: Float, b: Float) = FloatArray(4) { i -> if (i == 0) a else if (i == 1) b else 0.05f }

    @Test
    fun threeClipsEnrolAndAreStored() {
        val store = MemoryStore()
        val enrolment = VoiceEnrolment(FakeEmbedder(vec(1f, 0f)), store)
        val result = enrolment.enrol(listOf(clip(), clip(), clip()))
        assertTrue(result.isSuccess)
        assertNotNull(store.profile)
        assertEquals(3, store.profile!!.clips)
    }

    @Test
    fun twoClipsAreRefused() {
        val store = MemoryStore()
        val result = VoiceEnrolment(FakeEmbedder(vec(1f, 0f)), store).enrol(listOf(clip(), clip()))
        assertTrue(result.isFailure)
        assertNull(store.profile)
    }

    @Test
    fun aClipWithNoEmbeddingRefusesTheWholeEnrolment() {
        val store = MemoryStore()
        val result = VoiceEnrolment(FakeEmbedder(null), store).enrol(listOf(clip(), clip(), clip()))
        assertTrue(result.isFailure)
        assertTrue(result.exceptionOrNull()!!.message!!.contains("no embedding"))
        assertNull(store.profile)
    }

    @Test
    fun theThresholdIsPersistedAndClamped() {
        val store = MemoryStore()
        val enrolment = VoiceEnrolment(FakeEmbedder(vec(1f, 0f)), store)
        assertEquals(0.60f, enrolment.setThreshold(0.6f).threshold, 0.001f)
        assertEquals(0.05f, enrolment.setThreshold(-3f).threshold, 0.001f)
        assertEquals(0.95f, enrolment.setThreshold(4f).threshold, 0.001f)
        assertEquals("the last write wins", 0.95f, store.loadSettings().threshold, 0.001f)
    }

    @Test
    fun theSameVoiceIsAcceptedAndAnotherIsRefusedWithItsScore() {
        val store = MemoryStore()
        val enrolment = VoiceEnrolment(FakeEmbedder(vec(1f, 0f)), store)
        enrolment.enrol(listOf(clip(), clip(), clip()))
        assertTrue(enrolment.verify(clip()).accepted)
        val other = VoiceEnrolment(FakeEmbedder(vec(0f, 1f)), store)
        val decision = other.verify(clip())
        assertFalse(decision.accepted)
        assertTrue(decision.reason, decision.reason.contains("below"))
    }

    @Test
    fun theProfileSurvivesBeingWrittenAndReadBack() {
        val store = MemoryStore()
        val enrolment = VoiceEnrolment(FakeEmbedder(vec(1f, 0f)), store)
        enrolment.enrol(listOf(clip(), clip(), clip()))
        val text = ProfileCodec.encode(store.profile!!)
        val decoded = ProfileCodec.decode(text)
        assertNotNull(decoded)
        assertTrue(decoded!!.score(Embedding(vec(1f, 0f))) > 0.99f)
        assertNull(ProfileCodec.decode("not json"))
        assertNull(ProfileCodec.decode(null))
    }

    @Test
    fun forgettingRemovesTheProfile() {
        val store = MemoryStore()
        val enrolment = VoiceEnrolment(FakeEmbedder(vec(1f, 0f)), store)
        enrolment.enrol(listOf(clip(), clip(), clip()))
        enrolment.forget()
        assertNull(store.loadProfile())
    }
}
