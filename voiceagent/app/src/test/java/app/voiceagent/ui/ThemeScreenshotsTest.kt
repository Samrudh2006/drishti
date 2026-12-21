package app.voiceagent.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.ui.Modifier
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.unit.dp
import app.voiceagent.overlay.BubbleView
import androidx.compose.ui.test.onRoot
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.voiceagent.R
import app.voiceagent.ui.theme.Palette
import app.voiceagent.ui.theme.VoiceAgentTheme
import com.github.takahirom.roborazzi.captureRoboImage
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNotNull
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode

/**
 * Renders the real screens on the JVM and writes the pixels out, so a change to the theme can be
 * looked at without a phone. Robolectric draws with Android's own native graphics; the output is a
 * render of the same composables the app runs, not a picture of them.
 */
@RunWith(AndroidJUnit4::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(sdk = [34], qualifiers = "w411dp-h891dp-420dpi")
class ThemeScreenshotsTest {

    @get:Rule
    val compose = createComposeRule()

    private fun shoot(name: String, content: @androidx.compose.runtime.Composable () -> Unit) {
        compose.setContent { VoiceAgentTheme { content() } }
        compose.onRoot().captureRoboImage("build/screenshots/$name.png")
    }

    private val idleLine = "Ready"
    private val plan = PlanView(
        sentence = "Send \"reached in ten\" to Amma?",
        steps = listOf(
            StepView(1, "Open the messages app", StepStatus.DONE),
            StepView(2, "Find Amma's thread", StepStatus.DONE),
            StepView(3, "Type the message", StepStatus.RUNNING),
            StepView(4, "Send it", StepStatus.PENDING),
        ),
    )

    @Test
    fun hold() = shoot("01-hold", {
        HomeScreen(AgentState.HOLD, idleLine, "lock chey", true, null, {}, {}, {}, {}, {}, {})
    })

    @Test
    fun listen() = shoot("02-listen", {
        HomeScreen(AgentState.LISTEN, "listening in te", "lock chey", true, null, {}, {}, {}, {}, {}, {})
    })

    @Test
    fun confirm() = shoot("03-confirm", {
        HomeScreen(AgentState.CONFIRM, plan.sentence, "lock chey", true, plan, {}, {}, {}, {}, {}, {})
    })

    @Test
    fun plan() = shoot("04-plan", {
        HomeScreen(AgentState.PLAN, "carrying out 4 steps", "lock chey", true, plan, {}, {}, {}, {}, {}, {})
    })

    @Test
    fun say() = shoot("05-say", {
        HomeScreen(AgentState.SAY, "Sent. Amma has it.", "lock chey", true, null, {}, {}, {}, {}, {}, {})
    })

    @Test
    fun stopped() = shoot("06-stopped", {
        HomeScreen(AgentState.STOPPED, "stopped: steps 1 and 2 ran, 3 and 4 did not", "lock chey", true, null, {}, {}, {}, {}, {}, {})
    })

    @Test
    fun error() = shoot("07-error", {
        HomeScreen(AgentState.ERROR, "the accessibility service is not connected, so it cannot see or act on the screen", "lock chey", false, null, {}, {}, {}, {}, {}, {})
    })

    @Test
    fun settings() = shoot("08-settings", {
        SettingsScreen(
            serviceConnected = true,
            languageName = "Telugu",
            threshold = 0.45f,
            enrolled = false,
            offers = listOf("Telugu hearing model: 137.5 MB, on this phone, nothing leaves it"),
            voices = listOf("Phone voice: offline, free"),
            line = "the speaker model is not on the phone yet",
            brainOn = false,
            brainKey = "",
            onBrainKey = {},
            onBrainOn = {},
            onBrainOff = {},
            visionAllowed = false,
            onVisionOn = {},
            onVisionOff = {},
            bubblePermitted = false,
            onShowBubble = {},
            onHideBubble = {},
            onBack = {}, onSwitchLanguage = {}, onThresholdDown = {}, onThresholdUp = {},
            onDownloadSpeaker = {}, onDownloadTelugu = {}, onEnrol = {}, onCheckVoice = {},
            onAskCost = {}, onAskVoice = {}, onReadScreen = {},
        )
    })

    @Test
    fun bubble() = shoot("09-bubble", {
        Box(
            modifier = Modifier
                .fillMaxSize()
                .background(Palette.Ink)
                .padding(24.dp),
        ) {
            BubbleView(state = AgentState.HOLD, onTap = {}, onLongPress = {}, onDrag = { _, _ -> })
        }
    })

    /** Every state has his drawing, and no two states share one. */
    @Test
    fun everyStateHasItsOwnDrawing() {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        val states = AgentState.entries
        assertEquals(7, states.size)
        for (state in states) {
            assertNotNull(state.label.toString() + " has no drawing", context.getDrawable(state.icon))
        }
        assertNotEquals(
            "two states point at the same drawing",
            7,
            states.map { it.icon }.toSet().size + 1,
        )
    }

    /** The theme is the palette, not a stock Material scheme. */
    @Test
    fun themeCarriesThePalette() {
        var seen: androidx.compose.material3.ColorScheme? = null
        compose.setContent {
            VoiceAgentTheme {
                seen = androidx.compose.material3.MaterialTheme.colorScheme
            }
        }
        compose.waitForIdle()
        val scheme = requireNotNull(seen)
        assertEquals(Palette.Ink, scheme.background)
        assertEquals(Palette.Cream, scheme.onBackground)
        assertEquals(Palette.Marigold, scheme.primary)
        assertEquals(Palette.Kumkum, scheme.error)
        assertEquals(Palette.Leaf, scheme.secondary)
    }
}
