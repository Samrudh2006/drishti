package app.voiceagent.voiceid

import android.content.Context

/** App-private storage for the enrolled voice and the threshold. Nothing leaves the phone. */
class PrefsEnrolmentStore(context: Context) : EnrolmentStore {

    private val prefs = context.getSharedPreferences("voice_id", Context.MODE_PRIVATE)

    override fun loadProfile(): VoiceProfile? = ProfileCodec.decode(prefs.getString(KEY_PROFILE, null))

    override fun saveProfile(profile: VoiceProfile) {
        prefs.edit().putString(KEY_PROFILE, ProfileCodec.encode(profile)).apply()
    }

    override fun loadSettings(): VoiceIdSettings = VoiceIdSettings(
        threshold = prefs.getFloat(KEY_THRESHOLD, 0.45f),
        enabled = prefs.getBoolean(KEY_ENABLED, true),
    )

    override fun saveSettings(settings: VoiceIdSettings) {
        prefs.edit()
            .putFloat(KEY_THRESHOLD, settings.threshold)
            .putBoolean(KEY_ENABLED, settings.enabled)
            .apply()
    }

    override fun clear() {
        prefs.edit().clear().apply()
    }

    private companion object {
        const val KEY_PROFILE = "profile"
        const val KEY_THRESHOLD = "threshold"
        const val KEY_ENABLED = "enabled"
    }
}
