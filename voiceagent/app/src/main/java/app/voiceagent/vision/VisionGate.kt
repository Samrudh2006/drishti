package app.voiceagent.vision

/**
 * Whether the app may look at the screen as a picture rather than as text. It is off until the
 * person using the phone turns it on, and it stays off across restarts only because the answer was
 * given once and stored. Nothing here captures anything: the gate decides, and with it closed the
 * agent still reads the screen as text.
 */
class VisionGate(private val store: VisionStore) {

    enum class Decision { ALLOWED, OFF_BY_CHOICE }

    fun decision(): Decision = if (store.read()) Decision.ALLOWED else Decision.OFF_BY_CHOICE

    fun allowed(): Boolean = decision() == Decision.ALLOWED

    fun setAllowed(value: Boolean) {
        store.write(value)
    }

    /** What the screen can still do while pictures are off, for the line that has to say so. */
    fun withoutPictures(): String =
        "it can still read the screen as text, but it cannot see pictures, colours or layout"
}

/** The bit that remembers the answer. A plain interface so the gate can be tested without Android. */
interface VisionStore {
    fun read(): Boolean
    fun write(value: Boolean)
}
