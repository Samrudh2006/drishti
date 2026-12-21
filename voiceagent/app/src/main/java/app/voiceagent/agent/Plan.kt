package app.voiceagent.agent

/** One way to find a node on the current screen. Resolution order: ref, viewId, text, index. */
data class Target(
    val ref: String? = null,
    val viewId: String? = null,
    val text: String? = null,
    val matchMode: String = "exact",
    val index: Int = 0,
)

sealed class Action {
    data class Click(val target: Target) : Action()
    data class SetText(val target: Target, val text: String) : Action()
    data class Scroll(val target: Target?, val direction: String) : Action()
    data class Global(val name: String) : Action()
    data class Launch(val packageName: String) : Action()
    data class TapPoint(val x: Int, val y: Int) : Action()
    data class WaitFor(val expect: Expect) : Action()
}

/** What must be true on a fresh screen read for a step to count as done. */
sealed class Expect {
    data class TextPresent(val value: String, val mode: String = "contains") : Expect()
    data class TextAbsent(val value: String) : Expect()
    data class FieldValue(val target: Target, val value: String) : Expect()
    data class ToggleState(val target: Target, val on: Boolean) : Expect()
    data class PackageIs(val packageName: String) : Expect()
    data class CountAtLeast(val target: Target, val n: Int) : Expect()
    data class ScreenChanged(val fromSeq: Long) : Expect()
    /** For a device action that turns the display off: the screen is off or the keyguard is up. */
    data class ScreenOff(val unused: Boolean = true) : Expect()
}

/**
 * A step is an action plus a checkable expectation. [expect] has no default and no null: a step that
 * cannot be checked may not exist.
 */
data class Step(
    val id: Int,
    val action: Action,
    val expect: Expect,
    val say: String? = null,
    val irreversible: Boolean = false,
    val timeoutMs: Long = 4_000,
)

data class Plan(
    val goal: String,
    val language: String,
    val packageHint: String?,
    val steps: List<Step>,
    val source: String,
)

enum class Verdict { VERIFIED, CONTRADICTED, UNKNOWN }

data class Verification(
    val verdict: Verdict,
    val observed: String,
    val reason: String,
)

data class StepResult(
    val step: Step,
    val verification: Verification,
    val attempts: Int,
    val dispatchedAtMs: Long,
    val settledAtMs: Long,
)

data class RunResult(
    val plan: Plan,
    val steps: List<StepResult>,
    val spokenAnswer: String,
    val stopped: Boolean = false,
) {
    /** An empty plan claims nothing: verified requires at least one step that passed. */
    val verified: Boolean get() = steps.isNotEmpty() && steps.size == plan.steps.size &&
        steps.all { it.verification.verdict == Verdict.VERIFIED }
}
