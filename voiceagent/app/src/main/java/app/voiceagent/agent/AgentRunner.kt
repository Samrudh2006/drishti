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
) {

    sealed class Outcome {
        data class Ready(val plan: Plan, val needsConfirmation: Boolean, val sentence: String) : Outcome()
        data class Refused(val reason: String) : Outcome()
    }

    fun prepare(phrase: String): Outcome {
        val service = AgentAccessibilityService.instance
            ?: return Outcome.Refused("the accessibility service is not connected, so it cannot see or act on the screen")
        val match: IntentMatch = matcher.match(phrase)
            ?: return Outcome.Refused("no recipe matched that. The model that would plan it is not in this build yet")
        val plan = matcher.planFor(match, phrase)
        if (plan.steps.isEmpty()) return Outcome.Refused("that recipe only reads the screen, and reading is not wired to speech yet")
        val irreversible = plan.steps.firstOrNull { it.irreversible }
        return if (irreversible != null) {
            Outcome.Ready(plan, true, confirmSentence(plan, match))
        } else {
            Outcome.Ready(plan, false, "")
        }
    }

    fun run(plan: Plan, confirmed: Boolean): String {
        val service = AgentAccessibilityService.instance ?: return "the accessibility service is not connected"
        val gateway = ServiceScreenGateway(context, service)
        val result = Executor(confirm = { confirmed }).run(plan, gateway)
        return result.spokenAnswer
    }

    /** Names the target and the consequence in one sentence, as the confirmation gate requires. */
    private fun confirmSentence(plan: Plan, match: IntentMatch): String {
        val target = match.slots["contact"] ?: match.slots["song"] ?: "this phone"
        val words = match.slots["text"]
        return if (words != null) "Send \"$words\" to $target?" else "Lock the phone?"
    }
}
