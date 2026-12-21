package app.voiceagent.service

import android.app.admin.DeviceAdminReceiver

/**
 * Device administrator, used for exactly one thing: locking the screen when the accessibility
 * action is unavailable. The admin is requested only after the lighter path has actually failed,
 * and the screen that requests it says that in one sentence.
 */
class LockAdminReceiver : DeviceAdminReceiver()
