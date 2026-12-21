package app.voiceagent.voiceid

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import kotlin.math.cos
import kotlin.math.sin

class VoiceIdTest {

    /** A synthetic embedding at a given angle; the cosine between two of them is easy to reason about. */
    private fun at(degrees: Double, size: Int = 8): Embedding =
        Embedding(FloatArray(size) { i -> if (i == 0) cos(Math.toRadians(degrees)).toFloat() else if (i == 1) sin(Math.toRadians(degrees)).toFloat() else 0.1f })

    private fun profile(): VoiceProfile = VoiceProfile.enrol(listOf(at(0.0), at(2.0), at(4.0))).getOrThrow()

    @Test
    fun enrolmentNeedsThreeClips() {
        assertTrue(VoiceProfile.enrol(listOf(at(0.0), at(1.0))).isFailure)
        assertTrue(VoiceProfile.enrol(listOf(at(0.0), at(1.0), at(2.0))).isSuccess)
    }

    @Test
    fun enrolmentRefusesClipsOfDifferentShapes() {
        assertTrue(VoiceProfile.enrol(listOf(at(0.0), at(1.0), at(2.0, size = 4))).isFailure)
    }

    @Test
    fun theEnrolledVoiceIsAccepted() {
        val decision = VoiceId.verify(profile(), at(3.0), VoiceIdSettings())
        assertTrue(decision.reason, decision.accepted)
        assertTrue(decision.score > 0.9f)
    }

    @Test
    fun anotherVoiceIsRefused() {
        val decision = VoiceId.verify(profile(), at(80.0), VoiceIdSettings())
        assertFalse(decision.reason, decision.accepted)
        assertTrue("the refusal must state the score: ${decision.reason}", decision.reason.contains("below"))
    }

    @Test
    fun theThresholdIsVisibleAndTunable() {
        val distant = at(60.0)
        val strict = VoiceId.verify(profile(), distant, VoiceIdSettings(threshold = 0.9f))
        val loose = VoiceId.verify(profile(), distant, VoiceIdSettings(threshold = 0.2f))
        assertFalse(strict.accepted)
        assertTrue(loose.accepted)
        assertEquals(0.45f, VoiceIdSettings().threshold)
    }

    @Test
    fun noEnrolmentMeansNoAccess() {
        val decision = VoiceId.verify(null, at(1.0), VoiceIdSettings())
        assertFalse(decision.accepted)
        assertTrue(decision.reason.contains("no voice enrolled"))
    }

    @Test
    fun switchingTheCheckOffIsItsOwnDecision() {
        assertTrue(VoiceId.verify(null, null, VoiceIdSettings(enabled = false)).accepted)
    }

    @Test
    fun theModelConstantsMatchTheFileThatWasDownloaded() {
        assertEquals(26_530_589L, SpeakerModel.BYTES)
        assertEquals("ce2c5db3fb2c438f1d58de35577c951bc27ea0d41ef74968de4a480a1a59e39b", SpeakerModel.SHA256)
        assertTrue(SpeakerModel.URL.endsWith("wespeaker_en_voxceleb_resnet34_LM.onnx"))
    }
}
