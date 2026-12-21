package app.voiceagent.brain

import android.content.Context

/**
 * Remembers the brain's answers on this phone. Everything defaults to off: a missing preference
 * reads as false and an empty key, so a fresh install has the local path and nothing else.
 */
class PrefsBrainStore(context: Context) {
    private val prefs = context.getSharedPreferences("brain", Context.MODE_PRIVATE)

    fun load(): BrainSettings = BrainSettings(
        groqEnabled = prefs.getBoolean(KEY_ENABLED, false),
        groqApiKey = prefs.getString(KEY_API_KEY, "").orEmpty(),
        visionEnabled = prefs.getBoolean(KEY_VISION, false),
        visionConsent = prefs.getBoolean(KEY_CONSENT, false),
    )

    fun save(settings: BrainSettings) {
        prefs.edit()
            .putBoolean(KEY_ENABLED, settings.groqEnabled)
            .putString(KEY_API_KEY, settings.groqApiKey)
            .putBoolean(KEY_VISION, settings.visionEnabled)
            .putBoolean(KEY_CONSENT, settings.visionConsent)
            .apply()
    }

    private companion object {
        const val KEY_ENABLED = "groq_enabled"
        const val KEY_API_KEY = "groq_key"
        const val KEY_VISION = "vision_enabled"
        const val KEY_CONSENT = "vision_consent"
    }
}
