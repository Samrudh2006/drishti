package app.voiceagent.ui.theme

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable

private val VoiceAgentColors = darkColorScheme(
    primary = Palette.Marigold,
    onPrimary = Palette.Ink,
    secondary = Palette.Leaf,
    onSecondary = Palette.Cream,
    tertiary = Palette.Marigold,
    onTertiary = Palette.Ink,
    background = Palette.Ink,
    onBackground = Palette.Cream,
    surface = Palette.Ink,
    onSurface = Palette.Cream,
    surfaceVariant = Palette.InkRaised,
    onSurfaceVariant = Palette.CreamQuiet,
    surfaceContainer = Palette.InkRaised,
    error = Palette.Kumkum,
    onError = Palette.Cream,
    outline = Palette.Hairline,
    outlineVariant = Palette.Hairline,
)

/**
 * One theme, dark by design: the warm dark ground, cream text and the marigold accent. There is no
 * light variant because the product does not have one.
 */
@Composable
fun VoiceAgentTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = VoiceAgentColors,
        typography = VoiceAgentType,
        content = content,
    )
}
