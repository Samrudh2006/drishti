package app.voiceagent.service

import android.accessibilityservice.AccessibilityService
import android.app.KeyguardManager
import android.content.Context
import android.os.Build
import android.os.PowerManager
import android.util.Log
import android.view.accessibility.AccessibilityEvent
import app.voiceagent.screen.Snapshot
import java.util.concurrent.atomic.AtomicLong

/**
 * Reads the screen on demand. Events are only used for two things: the settle detector and the
 * foreground-package guard. onAccessibilityEvent must return in single-digit milliseconds.
 */
class AgentAccessibilityService : AccessibilityService() {

    private val reader = SnapshotReader()
    private val seq = AtomicLong(0)

    override fun onServiceConnected() {
        super.onServiceConnected()
        instance = this
        connected = true
        // One line, in the app's own log, so a device check can prove from outside that the
        // service connected. An instrumented test cannot prove this: it takes over the
        // app's process, and the framework's bind to this service never completes while
        // instrumentation owns that process (runs 50834880899 and 50840019951).
        Log.i(TAG, "connected")
    }

    override fun onDestroy() {
        connected = false
        instance = null
        super.onDestroy()
    }

    override fun onInterrupt() = Unit

    override fun onAccessibilityEvent(event: AccessibilityEvent?) {
        event ?: return
        lastEventAtMs = event.eventTime
        lastEventPackage = event.packageName?.toString()
    }

    fun snapshot(): Snapshot {
        val now = System.currentTimeMillis()
        val s = seq.incrementAndGet()
        val root = try {
            rootInActiveWindow
        } catch (t: Throwable) {
            null
        }
        val snapshot = reader.read(root, s, now)
        Log.d(TAG, "read ${snapshot.nodes.size} node(s)")
        val power = getSystemService(Context.POWER_SERVICE) as PowerManager
        val keyguard = getSystemService(Context.KEYGUARD_SERVICE) as KeyguardManager
        return snapshot.copy(
            screenOn = power.isInteractive,
            keyguardShowing = keyguard.isKeyguardLocked,
        )
    }

    /**
     * Global actions, including locking the display. Returns what the platform accepted; the
     * caller still has to verify, because an accepted action is not a changed screen.
     */
    fun performGlobalByName(name: String): Boolean = when (name) {
        "back" -> performGlobalAction(GLOBAL_ACTION_BACK)
        "home" -> performGlobalAction(GLOBAL_ACTION_HOME)
        "recents" -> performGlobalAction(GLOBAL_ACTION_RECENTS)
        "notifications" -> performGlobalAction(GLOBAL_ACTION_NOTIFICATIONS)
        "lock_screen" -> if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
            performGlobalAction(GLOBAL_ACTION_LOCK_SCREEN)
        } else {
            false
        }
        else -> false
    }

    companion object {
        const val TAG = "AgentAccessibility"
        @Volatile var instance: AgentAccessibilityService? = null
        @Volatile var connected: Boolean = false
        @Volatile var lastEventAtMs: Long = 0L
        @Volatile var lastEventPackage: String? = null
    }
}
