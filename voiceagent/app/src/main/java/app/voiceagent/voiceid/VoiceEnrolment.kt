package app.voiceagent.voiceid

import org.json.JSONArray
import org.json.JSONObject

/** Where the enrolled profile and the threshold live. App-private storage on the phone. */
interface EnrolmentStore {
    fun loadProfile(): VoiceProfile?
    fun saveProfile(profile: VoiceProfile)
    fun loadSettings(): VoiceIdSettings
    fun saveSettings(settings: VoiceIdSettings)
    fun clear()
}

/**
 * Enrolment and verification as pure steps over an embedder, so the rules can be tested without a
 * microphone: three clips minimum, a mean centroid, and a threshold that is read back and shown.
 */
class VoiceEnrolment(
    private val embedder: SpeakerEmbedder,
    private val store: EnrolmentStore,
    private val sampleRate: Int = 16_000,
) {
    data class Clip(val samples: FloatArray)

    /** Returns the number of clips accepted, or a refusal naming why. */
    fun enrol(clips: List<Clip>): Result<VoiceProfile> {
        if (clips.size < VoiceProfile.MIN_CLIPS) {
            return Result.failure(IllegalArgumentException("need at least ${VoiceProfile.MIN_CLIPS} clips, got ${clips.size}"))
        }
        val embeddings = ArrayList<Embedding>(clips.size)
        for ((index, clip) in clips.withIndex()) {
            val embedding = embedder.embed(clip.samples, sampleRate)
                ?: return Result.failure(IllegalStateException("clip ${index + 1} produced no embedding"))
            embeddings.add(embedding)
        }
        val profile = VoiceProfile.enrol(embeddings).getOrElse { return Result.failure(it) }
        store.saveProfile(profile)
        return Result.success(profile)
    }

    fun verify(clip: Clip): VoiceDecision {
        val settings = store.loadSettings()
        val embedding = embedder.embed(clip.samples, sampleRate)
        return VoiceId.verify(store.loadProfile(), embedding, settings)
    }

    fun settings(): VoiceIdSettings = store.loadSettings()

    fun setThreshold(value: Float): VoiceIdSettings {
        val clamped = value.coerceIn(0.05f, 0.95f)
        val updated = store.loadSettings().copy(threshold = clamped)
        store.saveSettings(updated)
        return updated
    }

    fun setEnabled(enabled: Boolean): VoiceIdSettings {
        val updated = store.loadSettings().copy(enabled = enabled)
        store.saveSettings(updated)
        return updated
    }

    fun forget() = store.clear()
}

/** Serialises a profile as JSON so it can live in app-private storage. */
object ProfileCodec {

    fun encode(profile: VoiceProfile): String = JSONObject()
        .put("clips", profile.clips)
        .put("centroid", JSONArray(profile.centroid.values.map { it.toDouble() }))
        .toString()

    fun decode(text: String?): VoiceProfile? {
        if (text.isNullOrBlank()) return null
        return try {
            val root = JSONObject(text)
            val arr = root.getJSONArray("centroid")
            val values = FloatArray(arr.length()) { arr.getDouble(it).toFloat() }
            val clips = root.optInt("clips", VoiceProfile.MIN_CLIPS)
            // Rebuild through the same rule the enrolment uses: a centroid is a profile of clips.
            VoiceProfile.enrol(List(clips.coerceAtLeast(VoiceProfile.MIN_CLIPS)) { Embedding(values) }).getOrNull()
        } catch (t: Throwable) {
            null
        }
    }
}
