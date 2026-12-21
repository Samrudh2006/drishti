package app.voiceagent.agent

import android.content.Context
import app.voiceagent.brain.IntentMatch
import app.voiceagent.brain.RecipeMatcher
import app.voiceagent.service.AgentAccessibilityService
import app.voiceagent.service.ServiceScreenGateway
import app.voiceagent.skills.SkillMatcher
import app.voiceagent.voice.LanguageRouter

/**
 * Typed phrase to answer, with no model in the path: matcher, plan, executor, verifier. The text
 * entry point exists so the app is testable on a phone before the speech models are installed.
 */
class AgentRunner(
    private val context: Context,
    private val matcher: RecipeMatcher = RecipeMatcher(),
    private val skills: SkillMatcher = SkillMatcher(),
    private val router: LanguageRouter = LanguageRouter(),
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
        val match: IntentMatch? = matcher.match(phrase)
        val plan = if (match != null) {
            matcher.planFor(match, phrase)
        } else {
            // Recipes first, then the skill library; only then would a model be asked, and it is
            // not in this build.
            val language = router.route(phrase)
            val hit = skills.match(phrase, language)
                ?: return Outcome.Refused("no recipe or skill matched that. The model that would plan it is not in this build yet")
            skills.planFor(hit, phrase)
        }
        if (plan.steps.isEmpty()) return Outcome.Refused("that recipe only reads the screen, and reading is not wired to speech yet")
        val token = authorisation.gate().request(plan)
        return if (token != null) {
            Outcome.Ready(plan, token, confirmSentence(plan, match?.slots ?: emptyMap()))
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
    private fun confirmSentence(plan: Plan, slots: Map<String, String>): String {
        val target = slots["contact"] ?: slots["song"] ?: "this phone"
        val words = slots["text"]
        return if (words != null) "Send \"$words\" to $target?" else "Lock the phone?"
    }
}
