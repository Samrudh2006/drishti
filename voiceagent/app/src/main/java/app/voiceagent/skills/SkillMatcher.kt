package app.voiceagent.skills

import app.voiceagent.agent.Plan
import app.voiceagent.voice.Normalizer

/**
 * Matches an utterance against skill phrases. A phrase with a `{slot}` in it matches any words in
 * that position, so "open Spotify" and "open Clock" are one skill, not two.
 */
class SkillMatcher(
    private val skills: List<Skill> = SkillLibrary.builtIn,
    private val normalizer: Normalizer = Normalizer(),
) {
    data class Hit(val skill: Skill, val slots: Map<String, String>, val language: String)

    fun match(utterance: String, language: String = "en"): Hit? {
        if (utterance.isBlank()) return null
        val tokens = normalizer.tokens(utterance)
        for (skill in skills) {
            val candidates = skill.phrases[language].orEmpty() + skill.phrases.values.flatten()
            for (phrase in candidates) {
                val slots = matchPhrase(phrase, tokens) ?: continue
                return Hit(skill, slots, language)
            }
        }
        return null
    }

    fun planFor(hit: Hit, goal: String): Plan = hit.skill.plan(goal, hit.language)

    /**
     * The phrase is tokenised without the normaliser's punctuation stripping, because `{slot}` is
     * syntax and would otherwise be flattened into a literal word. Literal tokens are still
     * canonicalised, so "open" and "తెరువు" mean the same thing.
     */
    private fun phraseTokens(phrase: String): List<String> =
        phrase.lowercase().split(Regex("\\s+")).filter { it.isNotBlank() }.map { token ->
            if (token.startsWith("{") && token.endsWith("}")) token else (app.voiceagent.voice.Lexicon.canonical(token) ?: token)
        }

    /** Returns the slot values, or null when the phrase does not fit. */
    fun matchPhrase(phrase: String, tokens: List<String>): Map<String, String>? {
        val phraseTokens = phraseTokens(phrase)
        val slots = HashMap<String, String>()
        var i = 0
        var j = 0
        while (i < phraseTokens.size) {
            val p = phraseTokens[i]
            if (p.startsWith("{") && p.endsWith("}")) {
                val name = p.drop(1).dropLast(1)
                val start = j
                // A slot runs until the next literal phrase token, or to the end.
                val nextLiteral = phraseTokens.drop(i + 1).firstOrNull { !(it.startsWith("{") && it.endsWith("}")) }
                if (nextLiteral == null) {
                    if (j >= tokens.size) return null
                    slots[name] = tokens.drop(start).joinToString(" ")
                    j = tokens.size
                } else {
                    var k = j
                    while (k < tokens.size && tokens[k] != nextLiteral) k++
                    if (k == j) return null
                    slots[name] = tokens.subList(start, k).joinToString(" ")
                    j = k
                }
                i++
                continue
            }
            if (j >= tokens.size || tokens[j] != p) return null
            i++
            j++
        }
        return if (j == tokens.size) slots else null
    }
}
