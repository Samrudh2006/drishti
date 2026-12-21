package app.voiceagent.ui

import androidx.compose.material3.Text
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onRoot
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.github.takahirom.roborazzi.captureRoboImage
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode

/** Proves the screenshot path itself works before any screen depends on it. */
@RunWith(AndroidJUnit4::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(sdk = [34], qualifiers = "w411dp-h891dp-xxhdpi")
class ScreenshotSmokeTest {
    @get:Rule val compose = createComposeRule()

    @Test
    fun pixelsComeOut() {
        compose.setContent { Text("pixels", color = Color.White) }
        compose.onRoot().captureRoboImage("build/screenshots/smoke.png")
    }
}
