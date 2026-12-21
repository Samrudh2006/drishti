package app.voiceagent.ui.theme

import androidx.compose.ui.graphics.Color

/**
 * The product's own colours, taken from the Windows client's `tokens.json` and `palette.py`.
 * Ink and cream are the identity, marigold is the one accent, leaf is the lens, kumkum is error
 * and stop. Nothing here is a gradient and nothing glows.
 */
object Palette {
    val Ink = Color(0xFF151B2B)
    val Cream = Color(0xFFFBF1DE)
    val Leaf = Color(0xFF1E5B45)
    val Marigold = Color(0xFFE9A13B)
    val Kumkum = Color(0xFFC2402E)

    /** One flat step off the ink, for a panel that has to sit above the ground. */
    val InkRaised = Color(0xFF1D2438)

    /** Cream at 70%, for the second line of a two-line block. */
    val CreamQuiet = Color(0xB3FBF1DE)

    /** Cream at 12%, for hairlines. */
    val Hairline = Color(0x1FFBF1DE)
}
