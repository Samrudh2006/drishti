package app.voiceagent.service

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.content.Context
import android.graphics.Path
import android.os.Bundle
import android.view.accessibility.AccessibilityNodeInfo
import app.voiceagent.agent.Action
import app.voiceagent.agent.Expect
import app.voiceagent.agent.ScreenGateway
import app.voiceagent.agent.Verifier
import app.voiceagent.agent.Verdict
import app.voiceagent.screen.Snapshot
import app.voiceagent.screen.UiNode

/**
 * The real gateway. It is the only place that turns an Action into an AccessibilityNodeInfo call,
 * and it never reports success itself: it dispatches and returns, and the executor's verifier
 * decides from a fresh read whether anything happened.
 */
class ServiceScreenGateway(
    private val context: Context,
    private val service: AgentAccessibilityService,
) : ScreenGateway {

    private val quietMs = 250L
    private val pollMs = 60L

    override fun snapshot(): Snapshot = service.snapshot()

    override fun dispatch(action: Action, resolvedRef: String?): Boolean = when (action) {
        is Action.Launch -> launch(action.packageName)
        is Action.Click -> click(resolvedRef)
        is Action.SetText -> setText(resolvedRef, action.text)
        is Action.Scroll -> scroll(resolvedRef, action.direction)
        is Action.Global -> service.performGlobalByName(action.name)
        is Action.TapPoint -> tap(action.x, action.y)
        is Action.WaitFor -> true
    }

    override fun settle(dispatchedAtMs: Long, dispatchSeq: Long, expect: Expect, deadlineMs: Long): Snapshot {
        var last: Snapshot = snapshot()
        while (System.currentTimeMillis() < deadlineMs) {
            last = snapshot()
            if (last.seq > dispatchSeq) {
                val verdict = Verifier.evaluate(expect, last, dispatchedAtMs, dispatchSeq)
                if (verdict.verdict == Verdict.VERIFIED) return last
            }
            val quietFor = System.currentTimeMillis() - AgentAccessibilityService.lastEventAtMs
            if (AgentAccessibilityService.lastEventAtMs > dispatchedAtMs && quietFor >= quietMs) return last
            Thread.sleep(pollMs)
        }
        return last
    }

    override fun tapPoint(x: Int, y: Int): Boolean = tap(x, y)

    override fun lockWithDeviceAdmin(): Boolean = DeviceLocker.adminLock(context) != LockAttempt.UNAVAILABLE

    // ---------- mechanics ----------

    private fun launch(packageName: String): Boolean {
        val intent = context.packageManager.getLaunchIntentForPackage(packageName) ?: return false
        intent.addFlags(android.content.Intent.FLAG_ACTIVITY_NEW_TASK)
        context.startActivity(intent)
        return true
    }

    private fun root(): AccessibilityNodeInfo? = try {
        service.rootInActiveWindow
    } catch (t: Throwable) {
        null
    }

    /** Refs are path indices ("0/1/2"), so the live node is found by walking the same path. */
    private fun nodeFor(ref: String?): AccessibilityNodeInfo? {
        if (ref.isNullOrBlank()) return null
        var node = root() ?: return null
        for (part in ref.split('/').drop(1)) {
            val index = part.toIntOrNull() ?: return null
            val child = node.getChild(index) ?: return null
            node = child
        }
        return node
    }

    private fun clickable(node: AccessibilityNodeInfo?): AccessibilityNodeInfo? {
        var current = node
        var depth = 0
        while (current != null && depth < 12) {
            if (current.isClickable) return current
            current = current.parent
            depth++
        }
        return null
    }

    private fun click(ref: String?): Boolean {
        val node = nodeFor(ref) ?: return false
        val target = clickable(node) ?: node
        return target.performAction(AccessibilityNodeInfo.ACTION_CLICK)
    }

    private fun setText(ref: String?, text: String): Boolean {
        val node = nodeFor(ref) ?: return false
        node.performAction(AccessibilityNodeInfo.ACTION_FOCUS)
        val args = Bundle().apply {
            putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, text)
        }
        return node.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, args)
    }

    private fun scroll(ref: String?, direction: String): Boolean {
        val node = nodeFor(ref) ?: return false
        val action = if (direction == "backward") {
            AccessibilityNodeInfo.ACTION_SCROLL_BACKWARD
        } else {
            AccessibilityNodeInfo.ACTION_SCROLL_FORWARD
        }
        return node.performAction(action)
    }

    private fun tap(x: Int, y: Int): Boolean {
        val path = Path().apply { moveTo(x.toFloat(), y.toFloat()) }
        val gesture = GestureDescription.Builder()
            .addStroke(GestureDescription.StrokeDescription(path, 0, 60))
            .build()
        return service.dispatchGesture(gesture, null, null)
    }

    companion object {
        fun isAvailable(): Boolean = AgentAccessibilityService.connected
    }
}
