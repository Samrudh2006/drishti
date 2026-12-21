package app.voiceagent.overlay

import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Robolectric
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config

/**
 * The bubble is not allowed to appear without the draw-over-other-apps permission, and it has to
 * say so rather than fail quietly later. Robolectric can hold that line without a phone.
 */
@RunWith(AndroidJUnit4::class)
@Config(sdk = [34])
class BubbleServiceTest {

    @Test
    fun refusesToRunWithoutTheOverlayPermission() {
        val controller = Robolectric.buildService(BubbleService::class.java).create()
        val service = controller.get()
        assertTrue("the service must stop itself when it may not draw", shadowOf(service).isStoppedBySelf)
    }
}
