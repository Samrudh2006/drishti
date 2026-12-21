package app.voiceagent.voice

import com.voice.VoiceConfig

/** One row a person can read before anything is downloaded. */
data class ModelOffer(
    val language: String,
    val engineId: String,
    val family: String,
    val bundled: Boolean,
    val bytes: Long,
    val licence: String,
)

/**
 * What the consent screen shows, and the rule that nothing is fetched without a tap.
 * Sizes come from the module's config; a licence that is not recorded is shown as unknown rather
 * than guessed.
 */
/** A voice the person can choose for speech out, with what it costs and what it gives up. */
data class VoiceOffer(
    val id: String,
    val label: String,
    val licence: String,
    val bytes: Long,
    val recommended: Boolean,
    val limitation: String?,
    /** True only when the bytes are inside the APK, which means everyone paid for them. */
    val bundled: Boolean = false,
)

object ModelConsent {

    /** The Coqui Telugu voice as the voice lane specified it: exact bytes, exact licence string. */
    const val COQUI_TE_BYTES = 58_015_926L
    const val COQUI_TE_LICENCE = "Telugu voice: Coqui VITS (SYSPIN), CC BY 4.0"

    /**
     * Speech out. The system engine is the default because it is free, offline and pronounces
     * English; the Coqui voice is the alternative, and it cannot pronounce English words, so that
     * limitation is shown beside it rather than discovered later.
     */
    fun voices(): List<VoiceOffer> = listOf(
        VoiceOffer(
            id = "system",
            label = "The phone's own voice",
            licence = "system engine, no model downloaded",
            bytes = 0L,
            recommended = true,
            limitation = null,
        ),
        VoiceOffer(
            id = "onnx-coqui",
            label = "Coqui Telugu voice",
            licence = COQUI_TE_LICENCE,
            bytes = COQUI_TE_BYTES,
            recommended = false,
            limitation = "Telugu only: it cannot pronounce English words",
            bundled = false,
        ),
    )

    private val licences = mapOf(
        "nemo_ctc" to "MIT (IndicConformer)",
        "moonshine" to "MIT (Moonshine)",
        "whisper" to "MIT (Whisper)",
        "dolphin_ctc" to "Apache-2.0 (Dolphin)",
    )

    fun offers(config: VoiceConfig): List<ModelOffer> =
        config.routing.entries.mapNotNull { (language, engineId) ->
            val engine = config.engines.firstOrNull { it.id == engineId } ?: return@mapNotNull null
            ModelOffer(
                language = language,
                engineId = engine.id,
                family = engine.family,
                bundled = engine.bundled,
                bytes = if (engine.bundled) engine.downloadBytes else engine.downloadBytes,
                licence = licences[engine.family] ?: "unknown",
            )
        }.sortedBy { it.language }

    /** Only the rows that would actually cost the person a download. */
    fun toDownload(offers: List<ModelOffer>): List<ModelOffer> = offers.filter { !it.bundled }

    /** Decimal units, the same way Android's own storage screens count, so the number matches. */
    /**
     * What a row says about where the model is. A model that is in the APK is already paid for by
     * everyone who installed it, so the row says that rather than implying a choice.
     */
    fun asrRowText(offer: ModelOffer, presentInApp: Boolean): String {
        val where = when {
            presentInApp -> "in the app already"
            offer.bundled -> "not in this build yet"
            else -> "download, not on the phone yet"
        }
        val size = if (offer.bytes > 0) humanBytes(offer.bytes) else "size not stated"
        return "${offer.language}: ${offer.engineId} - $size - ${offer.licence} - $where"
    }

    fun voiceRowText(voice: VoiceOffer): String {
        val cost = when {
            voice.bytes == 0L -> "0 MB"
            voice.bundled -> "${humanBytes(voice.bytes)}, already included in this app"
            else -> "${humanBytes(voice.bytes)} download, not on the phone yet"
        }
        val tail = if (voice.recommended) " (default)" else ""
        val limit = voice.limitation?.let { " - $it" } ?: ""
        return "${voice.label} - $cost - ${voice.licence}$tail$limit"
    }

    fun humanBytes(bytes: Long): String {
        val mb = bytes / 1_000_000.0
        return if (mb >= 1000) "%.1f GB".format(mb / 1000) else "%.0f MB".format(mb)
    }

    /**
     * A download starts only on an explicit tap. There is no path here that fetches because a
     * language was selected, or because the app opened.
     */
    fun mayStart(confirmed: Boolean): Boolean = confirmed
}
