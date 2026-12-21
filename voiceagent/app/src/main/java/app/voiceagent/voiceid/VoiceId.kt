package app.voiceagent.voiceid

import kotlin.math.sqrt

/** One speaker embedding: a unit-length vector produced by the speaker model. */
class Embedding(val values: FloatArray) {
    init {
        require(values.isNotEmpty()) { "an embedding cannot be empty" }
    }

    fun normalised(): Embedding {
        var sum = 0.0
        for (v in values) sum += v.toDouble() * v
        val norm = sqrt(sum)
        if (norm == 0.0) return this
        return Embedding(FloatArray(values.size) { (values[it] / norm).toFloat() })
    }
}

/** The enrolled voice: the mean of the enrolment clips, normalised. */
class VoiceProfile private constructor(val centroid: Embedding, val clips: Int) {

    fun score(other: Embedding): Float {
        val a = centroid.normalised().values
        val b = other.normalised().values
        if (a.size != b.size) return 0f
        var dot = 0.0
        for (i in a.indices) dot += a[i].toDouble() * b[i].toDouble()
        return dot.toFloat().coerceIn(0f, 1f)
    }

    companion object {
        const val MIN_CLIPS = 3

        /** Enrolment needs at least three clips; fewer is refused rather than averaged hopefully. */
        fun enrol(clips: List<Embedding>): Result<VoiceProfile> {
            if (clips.size < MIN_CLIPS) {
                return Result.failure(IllegalArgumentException("need at least $MIN_CLIPS clips, got ${clips.size}"))
            }
            val size = clips.first().values.size
            if (clips.any { it.values.size != size }) {
                return Result.failure(IllegalArgumentException("clips have different embedding sizes"))
            }
            val mean = FloatArray(size)
            for (clip in clips) for (i in 0 until size) mean[i] += clip.values[i] / clips.size
            return Result.success(VoiceProfile(Embedding(mean).normalised(), clips.size))
        }
    }
}

data class VoiceIdSettings(
    /** Visible and changeable on purpose: a quiet room and a noisy one need different numbers. */
    val threshold: Float = 0.45f,
    val enabled: Boolean = true,
)

data class VoiceDecision(val accepted: Boolean, val score: Float, val reason: String)

/**
 * Only the enrolled voice drives the app. The threshold is stated in the settings, not hidden, and
 * a refusal names the score so the person can see why.
 */
object VoiceId {

    fun verify(profile: VoiceProfile?, embedding: Embedding?, settings: VoiceIdSettings): VoiceDecision {
        if (!settings.enabled) return VoiceDecision(true, 1f, "voice check is off")
        if (profile == null) return VoiceDecision(false, 0f, "no voice enrolled yet")
        if (embedding == null) return VoiceDecision(false, 0f, "no speech to check")
        val score = profile.score(embedding)
        return if (score >= settings.threshold) {
            VoiceDecision(true, score, "match %.3f at threshold %.3f".format(score, settings.threshold))
        } else {
            VoiceDecision(false, score, "not the enrolled voice: %.3f below %.3f".format(score, settings.threshold))
        }
    }
}

/** The speaker model, fetched rather than bundled. Size and hash measured from the file itself. */
object SpeakerModel {
    const val URL =
        "https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/wespeaker_en_voxceleb_resnet34_LM.onnx"
    const val BYTES = 26_530_589L
    const val SHA256 = "ce2c5db3fb2c438f1d58de35577c951bc27ea0d41ef74968de4a480a1a59e39b"
    const val LICENCE = "Apache-2.0 (WeSpeaker)"
}
