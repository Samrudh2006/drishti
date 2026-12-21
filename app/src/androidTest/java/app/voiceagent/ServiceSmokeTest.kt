package app.voiceagent

import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import app.voiceagent.service.AgentAccessibilityService
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith

/**
 * Runs on a device or an emulator only. The workflow enables the accessibility service through
 * `settings put secure enabled_accessibility_services` before this runs, so a green here means the
 * service connected and read a real tree - not that the code compiled.
 */
@RunWith(AndroidJUnit4::class)
class ServiceSmokeTest {

    @Test
    fun serviceConnectsAndReadsARealTree() {
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        instrumentation.uiAutomation.executeShellCommand("am start -a android.settings.SETTINGS").close()
        Thread.sleep(2_000)

        var connected = false
        for (i in 0 until 20) {
            if (AgentAccessibilityService.connected) { connected = true; break }
            Thread.sleep(500)
        }
        assertTrue("accessibility service did not connect", connected)

        val service = AgentAccessibilityService.instance
        assertTrue("service instance is null", service != null)
        val snapshot = service!!.snapshot()
        assertTrue("screen was not readable", snapshot.readable)
        assertTrue("tree had no nodes", snapshot.nodes.isNotEmpty())
    }
}
