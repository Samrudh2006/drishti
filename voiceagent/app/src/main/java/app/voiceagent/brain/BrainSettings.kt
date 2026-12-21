package app.voiceagent.brain

/**
 * What the brain is allowed to do. The local path is the default; the network brain is off until
 * someone turns it on and gives it a key; vision is off until they have been told the screen leaves
 * the phone and agreed.
 */
data class BrainSettings(
    val groqEnabled: Boolean = false,
    val groqApiKey: String = "",
    val visionEnabled: Boolean = false,
    val visionConsent: Boolean = false,
) {
    val groqUsable: Boolean get() = groqEnabled && groqApiKey.isNotBlank()

    /** Vision needs both the switch and the consent, and there is no path that sets one alone. */
    val visionUsable: Boolean get() = groqUsable && visionEnabled && visionConsent
}
