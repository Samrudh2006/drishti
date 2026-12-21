package app.voiceagent.service

import android.app.admin.DevicePolicyManager
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.os.Build

/** What the lock attempt did, so the caller can say it rather than guess it. */
enum class LockAttempt { ACCEPTED, UNAVAILABLE }

/**
 * Two paths, in order: the accessibility global action (no extra permission, API 28+), then device
 * administrator (a heavier consent screen, used only when the first is unavailable). Neither is
 * trusted to have worked; the verifier reads the screen state back either way.
 */
object DeviceLocker {

    fun accessibilityLock(service: AgentAccessibilityService): LockAttempt {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.P) return LockAttempt.UNAVAILABLE
        return if (service.performGlobalByName("lock_screen")) LockAttempt.ACCEPTED else LockAttempt.UNAVAILABLE
    }

    fun adminComponent(context: Context) = ComponentName(context, LockAdminReceiver::class.java)

    fun isAdminActive(context: Context): Boolean {
        val dpm = context.getSystemService(Context.DEVICE_POLICY_SERVICE) as DevicePolicyManager
        return dpm.isAdminActive(adminComponent(context))
    }

    /** The screen that asks for the heavier permission. Only shown after the lighter path failed. */
    fun requestAdminIntent(context: Context): Intent =
        Intent(DevicePolicyManager.ACTION_ADD_DEVICE_ADMIN).apply {
            putExtra(DevicePolicyManager.EXTRA_DEVICE_ADMIN, adminComponent(context))
            putExtra(
                DevicePolicyManager.EXTRA_ADD_EXPLANATION,
                context.getString(app.voiceagent.R.string.admin_explanation),
            )
        }

    fun adminLock(context: Context): LockAttempt {
        if (!isAdminActive(context)) return LockAttempt.UNAVAILABLE
        val dpm = context.getSystemService(Context.DEVICE_POLICY_SERVICE) as DevicePolicyManager
        return try {
            dpm.lockNow()
            LockAttempt.ACCEPTED
        } catch (t: SecurityException) {
            LockAttempt.UNAVAILABLE
        }
    }
}
