package app.voiceagent.brain

import app.voiceagent.voice.LanguageRouter
import app.voiceagent.voice.Normalizer

data class IntentMatch(
    val recipeId: String,
    val confidence: Double,
    val slots: Map<String, String>,
    val language: String,
)

/**
 * The fast path. Deterministic: normalised tokens, keyword sets per language including Tenglish
 * variants, slot extractors. A match above threshold produces a plan with no model call. A null
 * result is the only thing that is allowed to reach the model.
 */
class RecipeMatcher(
    private val recipes: List<Recipe> = Recipes.all,
    private val normalizer: Normalizer = Normalizer(),
    private val router: LanguageRouter = LanguageRouter(),
) {
    fun match(raw: String): IntentMatch? {
        if (raw.isBlank()) return null
        val tokens = normalizer.tokens(raw)
        val language = router.route(raw)
        var best: IntentMatch? = null
        for (recipe in recipes) {
            val hits = tokens.count { recipe.keywords.contains(it) }
            if (hits == 0) continue
            val slots = recipe.slots(raw, tokens)
            if (!slots.keys.containsAll(recipe.requiredSlots)) continue
            val confidence = hits.toDouble() / recipe.keywords.size
            if (best == null || confidence > best.confidence) {
                best = IntentMatch(recipe.id, confidence, slots, language)
            }
        }
        return best
    }

    fun planFor(match: IntentMatch, goal: String): app.voiceagent.agent.Plan {
        val recipe = recipes.first { it.id == match.recipeId }
        return recipe.plan(match.slots, goal, match.language)
    }
}
