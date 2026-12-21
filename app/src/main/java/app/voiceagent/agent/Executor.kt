package app.voiceagent.agent

import app.voiceagent.screen.Snapshot

/**
 * The screen as the executor sees it. Implemented over the accessibility service on a device, and
 * over a fake in tests, which is what lets the rules below be tested without a phone.
 */
interface ScreenGateway {
    /** A fresh read. Never a cached tree. */
    fun snapshot(): Snapshot

    /** Dispatch an action against the snapshot the target was resolved on. True means accepted. */
    fun dispatch(action: Action, resolvedRef: String?): Boolean

    /**
     * Wait for the screen to settle and return a read taken after the dispatch: quiet for 250 ms,
     * or the expectation already true, or the deadline. Never a fixed sleep.
     */
    fun settle(dispatchedAtMs: Long, dispatchSeq: Long, expect: Expect, deadlineMs: Long): Snapshot

    /** Last-resort coordinate tap, always verified like any other action. */
    fun tapPoint(x: Int, y: Int): Boolean

    /**
     * Second path for a device action, used only when the first one was contradicted: the heavier
     * permission, asked for at most once per step.
     */
    fun lockWithDeviceAdmin(): Boolean = false
}

/**
 * Dispatch, settle, re-read, verify once. One fallback, then stop. Never continue past a failure.
 */
class Executor(
    private val confirm: (Step) -> Boolean = { true },
    private val clock: () -> Long = { System.currentTimeMillis() },
    private val shouldStop: () -> Boolean = { false },
) {

    fun run(plan: Plan, gateway: ScreenGateway): RunResult {
        val results = ArrayList<StepResult>(plan.steps.size)
        if (plan.steps.isEmpty()) {
            return RunResult(plan, results, answerFor(plan, results))
        }
        var current = gateway.snapshot()
        plan.packageHint?.let { hint ->
            if (current.readable && current.foregroundPackage != null && current.foregroundPackage != hint) {
                return RunResult(
                    plan = plan,
                    steps = emptyList(),
                    spokenAnswer = "Not starting: ${current.foregroundPackage} is in front, not the app this needs.",
                )
            }
        }

        for (step in plan.steps) {
            if (shouldStop()) {
                return RunResult(plan, results, "Stopped.", stopped = true)
            }
            if (step.irreversible && !confirm(step)) {
                results.add(StepResult(step, Verification(Verdict.CONTRADICTED, "cancelled by the user", "not_confirmed"), 0, 0, clock()))
                return RunResult(plan, results, answerFor(plan, results))
            }
            if (shouldStop()) {
                return RunResult(plan, results, "Stopped.", stopped = true)
            }
            val attempt = attempt(step, gateway, current)
            results.add(attempt)
            if (attempt.verification.verdict != Verdict.VERIFIED) {
                return RunResult(plan, results, answerFor(plan, results))
            }
            current = gateway.snapshot()
        }
        return RunResult(plan, results, answerFor(plan, results))
    }

    private fun attempt(step: Step, gateway: ScreenGateway, current: Snapshot): StepResult {
        val target = when (val a = step.action) {
            is Action.Click -> a.target
            is Action.SetText -> a.target
            else -> null
        }
        val resolved = target?.let { TargetResolver.resolve(it, current) }
        if (target != null && resolved?.node == null) {
            return StepResult(step, Verification(Verdict.CONTRADICTED, resolved?.reason ?: "target_not_found", "target_not_found"), 0, 0, clock())
        }

        val dispatchedAt = clock()
        val dispatchSeq = current.seq
        gateway.dispatch(step.action, resolved?.node?.ref)
        val settled = gateway.settle(dispatchedAt, dispatchSeq, step.expect, dispatchedAt + step.timeoutMs)
        var verdict = Verifier.evaluate(step.expect, settled, dispatchedAt, dispatchSeq)
        var attempts = 1
        if (verdict.verdict == Verdict.VERIFIED) {
            return StepResult(step, verdict, attempts, dispatchedAt, settled.takenAtMs)
        }
        if (verdict.verdict == Verdict.UNKNOWN) {
            return StepResult(step, verdict, attempts, dispatchedAt, settled.takenAtMs)
        }

        // One fallback only. A device action falls back to the heavier permission; anything else
        // falls back to a coordinate tap at the resolved bounds. Both are verified the same way.
        attempts = 2
        val fallbackAt = clock()
        val fallbackSeq = settled.seq
        val global = step.action as? Action.Global
        if (global != null && global.name == "lock_screen") {
            gateway.lockWithDeviceAdmin()
        } else {
            val node = resolved?.node
                ?: return StepResult(step, verdict, attempts, dispatchedAt, settled.takenAtMs)
            gateway.tapPoint(node.bounds.centerX, node.bounds.centerY)
        }
        val afterFallback = gateway.settle(fallbackAt, fallbackSeq, step.expect, fallbackAt + step.timeoutMs)
        verdict = Verifier.evaluate(step.expect, afterFallback, fallbackAt, fallbackSeq)
        return StepResult(step, verdict, attempts, fallbackAt, afterFallback.takenAtMs)
    }

    private fun answerFor(plan: Plan, results: List<StepResult>): String {
        val failed = results.firstOrNull { it.verification.verdict != Verdict.VERIFIED }
        return if (failed == null && results.size == plan.steps.size) {
            val evidence = results.lastOrNull()?.verification?.observed ?: ""
            "Done, and the screen shows it: $evidence"
        } else {
            val step = failed?.step?.id ?: 0
            val why = failed?.verification?.let { "${it.verdict} ${it.reason} - saw ${it.observed}" } ?: "no step ran"
            "Stopped at step $step: $why"
        }
    }
}
