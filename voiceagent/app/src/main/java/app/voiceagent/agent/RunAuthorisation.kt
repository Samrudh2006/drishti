package app.voiceagent.agent

/**
 * Turns a confirmation token into permission to run one plan, once. A plan with two irreversible
 * steps is authorised by one tap, because the person confirmed the whole action - but the token is
 * spent by that, so the same tap cannot authorise a second run.
 */
class RunAuthorisation(private val gate: ConfirmGate = ConfirmGate()) {

    fun needsConfirmation(plan: Plan): Boolean = plan.steps.any { it.irreversible }

    fun authorise(plan: Plan, token: ConfirmGate.Token?): Boolean {
        if (!needsConfirmation(plan)) return true
        if (token == null) return false
        return gate.approve(token, plan)
    }

    fun gate(): ConfirmGate = gate
}
