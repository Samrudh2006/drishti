package app.voiceagent.agent

import android.content.Context
import app.voiceagent.brain.IntentMatch
import app.voiceagent.brain.RecipeMatcher
import app.voiceagent.service.AgentAccessibilityService
import app.voiceagent.service.ServiceScreenGateway

/**
 * Typed phrase to answer, with no model in the path: matcher, plan, executor, verifier. The text
 * entry point exists so the app is testable on a phone before the speech models are installed.
 */
class AgentRunner(
    private val context: Context,
    private val matcher: RecipeMatcher = RecipeMatcher(),
    private val authorisation: RunAuthorisation = RunAuthorisation(),
) {

    sealed class Outcome {
        data class Ready(
            val plan: Plan,
            val token: ConfirmGate.Token?,
            val sentence: String,
        ) : Outcome() {
            val needsConfirmation: Boolean get() = token != null
        }
        data class Refused(val reason: String) : Outcome()
    }

    fun prepare(phrase: String): Outcome {
        val service = AgentAccessibilityService.instance
            ?: return Outcome.Refused("the accessibility service is not connected, so it cannot see or act on the screen")
        val match: IntentMatch = matcher.match(phrase)
            ?: return Outcome.Refused("no recipe matched that. The model that would plan it is not in this build yet")
        val plan = matcher.planFor(match, phrase)
        if (plan.steps.isEmpty()) return Outcome.Refused("that recipe only reads the screen, and reading is not wired to speech yet")
        val token = authorisation.gate().request(plan)
        return if (token != null) {
            Outcome.Ready(plan, token, confirmSentence(plan, match))
        } else {
            Outcome.Ready(plan, null, "")
        }
    }

    /** Runs only with a token that authorises exactly this plan, once. */
    fun run(plan: Plan, token: ConfirmGate.Token?): String {
        val service = AgentAccessibilityService.instance ?: return "the accessibility service is not connected"
        if (!authorisation.authorise(plan, token)) return "not confirmed: nothing was done"
        val gateway = ServiceScreenGateway(context, service)
        val result = Executor(confirm = { true }).run(plan, gateway)
        return result.spokenAnswer
    }

    fun cancel(token: ConfirmGate.Token?) {
        token?.let { authorisation.gate().cancel(it) }
    }

    /** Names the target and the consequence in one sentence, as the confirmation gate requires. */
    private fun confirmSentence(plan: Plan, match: IntentMatch): String {
        val target = match.slots["contact"] ?: match.slots["song"] ?: "this phone"
        val words = match.slots["text"]
        return if (words != null) "Send \"$words\" to $target?" else "Lock the phone?"
    }
}
