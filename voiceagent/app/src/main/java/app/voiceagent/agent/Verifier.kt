package app.voiceagent.agent

import app.voiceagent.core.Fuzzy
import app.voiceagent.screen.Snapshot

/**
 * The product. A step counts as done only when a screen read taken after the action says so.
 */
object Verifier {

    fun evaluate(
        expect: Expect,
        snapshot: Snapshot,
        dispatchedAtMs: Long,
        dispatchSeq: Long,
    ): Verification {
        if (!snapshot.readable) {
            return Verification(Verdict.UNKNOWN, "screen could not be read", "screen_unreadable")
        }
        if (snapshot.takenAtMs <= dispatchedAtMs || snapshot.seq <= dispatchSeq) {
            return Verification(
                Verdict.UNKNOWN,
                "snapshot seq=${snapshot.seq} takenAt=${snapshot.takenAtMs} is not after dispatch seq=$dispatchSeq at $dispatchedAtMs",
                "stale_snapshot",
            )
        }
        return when (expect) {
            is Expect.TextPresent -> {
                val hit = snapshot.texts().firstOrNull { t ->
                    when (expect.mode) {
                        "exact" -> Fuzzy.normalize(t) == Fuzzy.normalize(expect.value)
                        "fuzzy" -> Fuzzy.matches(t, expect.value)
                        else -> Fuzzy.normalize(t).contains(Fuzzy.normalize(expect.value))
                    }
                }
                if (hit != null) Verification(Verdict.VERIFIED, hit, "text_present")
                else Verification(Verdict.CONTRADICTED, "no node matched '${expect.value}'", "text_present")
            }
            is Expect.TextAbsent -> {
                val hit = snapshot.texts().firstOrNull { Fuzzy.normalize(it).contains(Fuzzy.normalize(expect.value)) }
                if (hit == null) Verification(Verdict.VERIFIED, "absent", "text_absent")
                else Verification(Verdict.CONTRADICTED, hit, "text_absent")
            }
            is Expect.FieldValue -> {
                val r = TargetResolver.resolve(expect.target, snapshot)
                val node = r.node
                if (node == null) Verification(Verdict.CONTRADICTED, r.reason, "field_not_found")
                else if (Fuzzy.normalize(node.text ?: "") == Fuzzy.normalize(expect.value))
                    Verification(Verdict.VERIFIED, node.text ?: "", "field_value")
                else Verification(Verdict.CONTRADICTED, node.text ?: "", "field_value")
            }
            is Expect.ToggleState -> {
                val r = TargetResolver.resolve(expect.target, snapshot)
                val node = r.node
                if (node == null) Verification(Verdict.CONTRADICTED, r.reason, "toggle_not_found")
                else if (node.checked == expect.on) Verification(Verdict.VERIFIED, "checked=${node.checked}", "toggle_state")
                else Verification(Verdict.CONTRADICTED, "checked=${node.checked}", "toggle_state")
            }
            is Expect.PackageIs -> {
                val pkg = snapshot.foregroundPackage
                if (pkg == expect.packageName) Verification(Verdict.VERIFIED, pkg, "package_is")
                else Verification(Verdict.CONTRADICTED, pkg ?: "no foreground package", "package_is")
            }
            is Expect.CountAtLeast -> {
                val n = snapshot.nodes.count { node ->
                    expect.target.text?.let { t ->
                        val nt = node.text ?: return@count false
                        Fuzzy.normalize(nt).contains(Fuzzy.normalize(t))
                    } ?: true
                }
                if (n >= expect.n) Verification(Verdict.VERIFIED, "$n rows", "count_at_least")
                else Verification(Verdict.CONTRADICTED, "$n rows", "count_at_least")
            }
            is Expect.ScreenOff -> {
                if (!snapshot.screenOn || snapshot.keyguardShowing) {
                    Verification(Verdict.VERIFIED, "screenOn=${snapshot.screenOn} keyguard=${snapshot.keyguardShowing}", "screen_off")
                } else {
                    Verification(Verdict.CONTRADICTED, "screen still on and no keyguard", "screen_off")
                }
            }
            is Expect.ScreenChanged -> {
                if (snapshot.seq > expect.fromSeq) Verification(Verdict.VERIFIED, "seq=${snapshot.seq}", "screen_changed")
                else Verification(Verdict.CONTRADICTED, "seq=${snapshot.seq}", "screen_changed")
            }
        }
    }
}
