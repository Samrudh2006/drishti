package app.voiceagent.service

import android.view.accessibility.AccessibilityNodeInfo
import app.voiceagent.screen.RectI
import app.voiceagent.screen.Snapshot
import app.voiceagent.screen.SnapshotBuilder
import app.voiceagent.screen.UiNode

/**
 * The only class that knows about AccessibilityNodeInfo. Everything downstream works on UiNode, so
 * an OEM quirk is a bug in this file instead of a bug in the product.
 */
class SnapshotReader {

    fun read(root: AccessibilityNodeInfo?, seq: Long, takenAtMs: Long): Snapshot {
        if (root == null) return Snapshot.unreadable(seq, takenAtMs, "no_root")
        root.refresh()
        val pkg = root.packageName?.toString()
        val tree = convert(root, "0") ?: return Snapshot.unreadable(seq, takenAtMs, "unreadable_root")
        return SnapshotBuilder.build(tree, seq, takenAtMs, pkg)
    }

    private fun convert(node: AccessibilityNodeInfo, ref: String): UiNode? {
        if (!node.isVisibleToUser) return null
        val rect = android.graphics.Rect()
        node.getBoundsInScreen(rect)
        val children = ArrayList<UiNode>(node.childCount)
        for (i in 0 until node.childCount) {
            val child = node.getChild(i) ?: continue
            try {
                convert(child, "$ref/$i")?.let { children.add(it) }
            } finally {
                child.recycle()
            }
        }
        val password = node.isPassword
        val role = roleOf(node.className?.toString(), node.isEditable, node.isCheckable)
        return UiNode(
            ref = ref,
            role = role,
            text = if (password) null else (node.text?.toString() ?: node.contentDescription?.toString()),
            hint = node.hintText?.toString(),
            viewId = node.viewIdResourceName,
            packageName = node.packageName?.toString() ?: "",
            bounds = RectI(rect.left, rect.top, rect.right, rect.bottom),
            clickable = node.isClickable,
            editable = node.isEditable,
            scrollable = node.isScrollable,
            checkable = node.isCheckable,
            checked = node.isChecked,
            enabled = node.isEnabled,
            visible = node.isVisibleToUser,
            children = children,
        )
    }

    private fun roleOf(className: String?, editable: Boolean, checkable: Boolean): String = when {
        className == null -> "unknown"
        editable || className.contains("EditText") -> "edit"
        className.contains("Button") -> "button"
        className.contains("Switch") || className.contains("CheckBox") -> "switch"
        className.contains("RecyclerView") || className.contains("ListView") -> "list"
        className.contains("ImageView") -> "image"
        checkable -> "switch"
        else -> "text"
    }
}
