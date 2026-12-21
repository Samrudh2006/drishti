package app.voiceagent.vision

import android.content.Context

/** Off until it is turned on: a missing preference reads as false. */
class PrefsVisionStore(context: Context) : VisionStore {
    private val prefs = context.getSharedPreferences("vision", Context.MODE_PRIVATE)

    override fun read(): Boolean = prefs.getBoolean(KEY, false)

    override fun write(value: Boolean) {
        prefs.edit().putBoolean(KEY, value).apply()
    }

    private companion object {
        const val KEY = "screen_pictures"
    }
}
