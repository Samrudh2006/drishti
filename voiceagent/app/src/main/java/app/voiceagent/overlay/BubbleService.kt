package app.voiceagent.overlay

import android.app.Service
import android.content.Context
import android.content.Intent
import android.graphics.PixelFormat
import android.os.IBinder
import android.provider.Settings
import android.view.Gravity
import android.view.WindowManager
import androidx.compose.ui.platform.ComposeView
import androidx.compose.ui.platform.ViewCompositionStrategy
import app.voiceagent.ui.AgentState
import app.voiceagent.ui.MainActivity
import app.voiceagent.ui.theme.VoiceAgentTheme

/**
 * The window that carries the bubble over other apps. It refuses to appear without the overlay
 * permission rather than failing silently later.
 */
class BubbleService : Service() {

    private var windowManager: WindowManager? = null
    private var view: ComposeView? = null
    private var params: WindowManager.LayoutParams? = null
    private var bounds: BubbleBounds = BubbleBounds(0, 0, 0)
    private var placement = BubblePlacement(0, 0)

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        if (!Settings.canDrawOverlays(this)) {
            stopSelf()
            return
        }
        val manager = getSystemService(Context.WINDOW_SERVICE) as WindowManager
        windowManager = manager
        val metrics = resources.displayMetrics
        val size = (SIZE_DP * metrics.density).toInt()
        bounds = BubbleBounds(metrics.widthPixels, metrics.heightPixels, size, (INSET_DP * metrics.density).toInt())

        val prefs = getSharedPreferences(PREFS, MODE_PRIVATE)
        placement = if (prefs.contains(KEY_X)) {
            BubblePlacement(prefs.getInt(KEY_X, 0), prefs.getInt(KEY_Y, 0))
        } else {
            BubblePlacement.initial(bounds)
        }

        val layout = WindowManager.LayoutParams(
            size,
            size,
            WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS,
            PixelFormat.TRANSLUCENT,
        ).apply {
            gravity = Gravity.TOP or Gravity.START
            x = placement.x
            y = placement.y
        }
        params = layout

        val compose = ComposeView(this).apply {
            setViewCompositionStrategy(ViewCompositionStrategy.DisposeOnDetachedFromWindow)
            setContent {
                VoiceAgentTheme {
                    BubbleView(
                        state = AgentState.HOLD,
                        onTap = { openApp() },
                        onLongPress = { stopSelf() },
                        onDrag = { dx, dy -> move(dx, dy) },
                    )
                }
            }
        }
        view = compose
        manager.addView(compose, layout)
    }

    private fun move(dx: Int, dy: Int) {
        val manager = windowManager ?: return
        val layout = params ?: return
        placement = placement.dragged(dx, dy, bounds)
        layout.x = placement.x
        layout.y = placement.y
        manager.updateViewLayout(view, layout)
    }

    private fun openApp() {
        val intent = Intent(this, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
        startActivity(intent)
    }

    override fun onDestroy() {
        view?.let { windowManager?.removeView(it) }
        view = null
        params?.let { layout ->
            getSharedPreferences(PREFS, MODE_PRIVATE).edit()
                .putInt(KEY_X, placement.x)
                .putInt(KEY_Y, placement.y)
                .apply()
        }
        super.onDestroy()
    }

    companion object {
        private const val SIZE_DP = 56
        private const val INSET_DP = 4
        private const val PREFS = "bubble"
        private const val KEY_X = "x"
        private const val KEY_Y = "y"

        /** Whether the bubble is allowed to appear at all on this phone. */
        fun permitted(context: Context): Boolean = Settings.canDrawOverlays(context)

        fun show(context: Context) {
            context.startService(Intent(context, BubbleService::class.java))
        }

        fun hide(context: Context) {
            context.stopService(Intent(context, BubbleService::class.java))
        }
    }
}
