package app.voiceagent

import android.app.Instrumentation
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import app.voiceagent.service.AgentAccessibilityService
import java.io.FileInputStream
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith

/**
 * Runs on a device or an emulator only.
 *
 * This test enables the accessibility service itself, through the shell, because
 * `connectedDebugAndroidTest` installs the APKs before it runs and an install removes the
 * package - which clears the `enabled_accessibility_services` setting and unbinds the
 * service. A workflow step that enabled it first was enabling it for a package that was
 * then deleted: the run showed the setting on, the component name right and the service
 * bound, and ten seconds later the test was waiting for a service its own install had
 * removed.
 *
 * So a green here means the service connected and read a real tree on this device, and it
 * means that without depending on the order of the steps that installed it.
 */
@RunWith(AndroidJUnit4::class)
class ServiceSmokeTest {

    @Test
    fun serviceConnectsAndReadsARealTree() {
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        enableThisService(instrumentation)

        instrumentation.uiAutomation.executeShellCommand("am start -a android.settings.SETTINGS").close()
        Thread.sleep(2_000)

        var connected = false
        for (i in 0 until 60) {
            if (AgentAccessibilityService.connected) { connected = true; break }
            Thread.sleep(500)
        }
        // Read back what the system actually holds, so a failure says whether the writes
        // landed at all. Without this the assertion said only "did not connect", which is
        // the same sentence for a write that never happened and for a service the manager
        // refused to bind.
        // The manager's own view, printed while the app is still installed. The dump the
        // workflow takes after the run is taken after Gradle has uninstalled the package,
        // so it shows an empty list however the test went - which is how two failures
        // looked identical to a run where nothing had been written at all.
        println("DUMPSYS ACCESSIBILITY:")
        println(shell(instrumentation, "dumpsys accessibility").take(4000))
        val componentNow = readSetting(instrumentation, "enabled_accessibility_services")
        val switchNow = readSetting(instrumentation, "accessibility_enabled")
        assertTrue(
            "accessibility service did not connect (enabled_accessibility_services=$componentNow, accessibility_enabled=$switchNow)",
            connected,
        )

        val service = AgentAccessibilityService.instance
        assertTrue("service instance is null", service != null)
        val snapshot = service!!.snapshot()
        assertTrue("screen was not readable", snapshot.readable)
        assertTrue("tree had no nodes", snapshot.nodes.isNotEmpty())
    }

    /**
     * The component is built from the package under test rather than typed out a second
     * time, so it cannot drift from the applicationId the way a copied literal can.
     */
    private fun readSetting(instrumentation: Instrumentation, name: String): String =
        shell(instrumentation, "settings get secure $name").trim()

    private fun shell(instrumentation: Instrumentation, command: String): String {
        val descriptor = instrumentation.uiAutomation.executeShellCommand(command)
        return try {
            FileInputStream(descriptor.fileDescriptor).use { String(it.readBytes()) }
        } finally {
            descriptor.close()
        }
    }

    private fun enableThisService(instrumentation: Instrumentation) {
        val component = "${instrumentation.targetContext.packageName}" +
            "/app.voiceagent.service.AgentAccessibilityService"
        // The switch is turned off, the component is written, and the switch is turned on
        // again. The manager re-reads the component list when the switch CHANGES, and
        // `accessibility_enabled` survives a reinstall while the component list does not -
        // Gradle reinstalls the app before this test runs, so the switch was already 1 and
        // writing 1 again was no change at all, which is why the service never bound on run
        // 50827866555 even though the same two writes from adb bound it minutes earlier.
        for (command in listOf(
            "settings put secure accessibility_enabled 0",
            "settings put secure enabled_accessibility_services $component",
            "settings put secure accessibility_enabled 1",
        )) {
            val descriptor = instrumentation.uiAutomation.executeShellCommand(command)
            try {
                FileInputStream(descriptor.fileDescriptor).use { it.readBytes() }
            } finally {
                descriptor.close()
            }
        }
    }
}
