package app.voiceagent.agent

import java.security.MessageDigest

/**
 * The confirmation gate. A token is bound to the exact bytes of the plan it was shown for, it can be
 * spent once, and it expires. A token for one plan cannot authorise another, and a spent token
 * cannot authorise anything - which is what makes "confirm" mean the thing he was shown.
 */
class ConfirmGate(
    private val clock: () -> Long = { System.currentTimeMillis() },
    private val timeoutMs: Long = 15_000,
) {
    data class Token(
        val id: String,
        val fingerprint: String,
        val sentence: String,
        val issuedAtMs: Long,
    )

    private val issued = HashMap<String, Token>()
    private val spent = HashSet<String>()

    /** Null when the plan has nothing irreversible in it, so nothing needs confirming. */
    fun request(plan: Plan): Token? {
        val first = plan.steps.firstOrNull { it.irreversible } ?: return null
        val token = Token(
            id = "c" + clock().toString(36) + Integer.toHexString(first.hashCode()),
            fingerprint = fingerprint(plan),
            sentence = sentenceFor(plan, first),
            issuedAtMs = clock(),
        )
        issued[token.id] = token
        return token
    }

    fun approve(token: Token, plan: Plan): Boolean {
        if (spent.contains(token.id)) return false
        val known = issued[token.id] ?: return false
        if (known.fingerprint != token.fingerprint) return false
        if (fingerprint(plan) != token.fingerprint) return false
        if (clock() - known.issuedAtMs > timeoutMs) {
            issued.remove(token.id)
            return false
        }
        issued.remove(token.id)
        spent.add(token.id)
        return true
    }

    fun cancel(token: Token) {
        issued.remove(token.id)
    }

    fun isPending(token: Token): Boolean = issued.containsKey(token.id) && !spent.contains(token.id)

    /** Stable over exactly what will be done: every step's action and expectation, in order. */
    fun fingerprint(plan: Plan): String {
        val text = buildString {
            append(plan.packageHint ?: "-")
            for (step in plan.steps) {
                append('|').append(step.id).append(':').append(step.action.toString())
                append("=>").append(step.expect.toString())
                append(if (step.irreversible) "!" else ".")
            }
        }
        val digest = MessageDigest.getInstance("SHA-256").digest(text.toByteArray())
        return digest.joinToString("") { "%02x".format(it) }
    }

    private fun sentenceFor(plan: Plan, step: Step): String {
        val action = step.action
        val what = when (action) {
            is Action.SetText -> "type \"${action.text}\""
            is Action.Click -> "tap ${action.target.text ?: action.target.viewId ?: "the control"}"
            is Action.Global -> if (action.name == "lock_screen") "lock the phone" else action.name
            is Action.Launch -> "open ${action.packageName}"
            else -> "do this"
        }
        return "Confirm: $what?"
    }
}
