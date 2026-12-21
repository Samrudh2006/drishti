package app.voiceagent.ui.theme

import androidx.compose.material3.Typography
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontVariation
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp
import app.voiceagent.R

/**
 * Quicksand for the wordmark and Noto Sans for everything that is read, as the brand tokens say.
 * Both are variable fonts under the SIL Open Font License; the weight is set per style rather than
 * faked, so nothing is synthesised bold.
 */
@OptIn(androidx.compose.ui.text.ExperimentalTextApi::class)
private fun variable(id: Int, weight: Int) = Font(
    id,
    FontWeight(weight),
    variationSettings = FontVariation.Settings(FontVariation.weight(weight)),
)

val Wordmark = FontFamily(variable(R.font.quicksand_variable, 700))

val Body = FontFamily(
    variable(R.font.noto_sans_variable, 400),
    variable(R.font.noto_sans_variable, 500),
    variable(R.font.noto_sans_variable, 700),
)

val VoiceAgentType = Typography(
    headlineMedium = TextStyle(
        fontFamily = Wordmark,
        fontWeight = FontWeight.Bold,
        fontSize = 26.sp,
        letterSpacing = (-0.3).sp,
    ),
    titleLarge = TextStyle(
        fontFamily = Body,
        fontWeight = FontWeight.Medium,
        fontSize = 20.sp,
    ),
    titleMedium = TextStyle(
        fontFamily = Body,
        fontWeight = FontWeight.Medium,
        fontSize = 16.sp,
    ),
    bodyLarge = TextStyle(
        fontFamily = Body,
        fontWeight = FontWeight.Normal,
        fontSize = 16.sp,
        lineHeight = 23.sp,
    ),
    bodyMedium = TextStyle(
        fontFamily = Body,
        fontWeight = FontWeight.Normal,
        fontSize = 14.sp,
        lineHeight = 20.sp,
    ),
    bodySmall = TextStyle(
        fontFamily = Body,
        fontWeight = FontWeight.Normal,
        fontSize = 13.sp,
        lineHeight = 18.sp,
    ),
    labelLarge = TextStyle(
        fontFamily = Body,
        fontWeight = FontWeight.Medium,
        fontSize = 15.sp,
    ),
)
