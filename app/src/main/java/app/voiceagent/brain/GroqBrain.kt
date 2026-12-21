package app.voiceagent.brain

import org.json.JSONArray
import org.json.JSONObject

/**
 * The optional network brain, off by default. It is only ever asked for a plan in JSON, only when
 * no recipe matched, and it never runs anything: whatever it returns goes through the same
 * validation and the same executor as a recipe.
 */
class GroqBrain(private val settings: BrainSettings) {

    data class Refusal(val reason: String)

    /** Text only. The screen goes as pruned text, never as a screenshot, on this path. */
    fun buildRequest(goal: String, language: String, screen: String): String {
        val system = """
            You turn one spoken instruction into a short plan for an Android phone.
            Answer with JSON only, no prose. Shape:
            {"goal":string,"language":string,"steps":[{"id":int,"action":{"type":"click|set_text|scroll|global|launch","target":{"text":string},"text":string},"expect":{"type":"text_present|package_is|field_value","value":string}}]}
            Every step needs an expect. Never invent an app package. If the instruction is unclear, answer {"refuse":string}.
        """.trimIndent()
        val body = JSONObject()
            .put("model", MODEL)
            .put("temperature", 0)
            .put("max_tokens", 220)
            .put("response_format", JSONObject().put("type", "json_object"))
            .put(
                "messages",
                JSONArray()
                    .put(JSONObject().put("role", "system").put("content", system))
                    .put(
                        JSONObject().put("role", "user").put(
                            "content",
                            "language=$language\ngoal=$goal\nscreen=$screen",
                        ),
                    ),
            )
        return body.toString()
    }

    fun canCall(): Boolean = settings.groqUsable

    /**
     * Vision is the fallback for screens the tree cannot describe, and it is read-only: it returns
     * a description, never an action.
     */
    fun canDescribeScreen(): Boolean = settings.visionUsable

    fun buildVisionRequest(language: String, imageBase64: String): String {
        val body = JSONObject()
            .put("model", VISION_MODEL)
            .put("temperature", 0)
            .put("max_tokens", 160)
            .put(
                "messages",
                JSONArray().put(
                    JSONObject().put("role", "user").put(
                        "content",
                        JSONArray()
                            .put(JSONObject().put("type", "text").put("text", "Describe this phone screen in $language in two sentences. Do not suggest actions."))
                            .put(
                                JSONObject().put("type", "image_url").put(
                                    "image_url",
                                    JSONObject().put("url", "data:image/jpeg;base64,$imageBase64"),
                                ),
                            ),
                    ),
                ),
            )
        return body.toString()
    }

    /** Parses a plan reply. Anything that is not a well-formed plan is a refusal, never a guess. */
    fun parsePlan(json: String): Result {
        val root = try {
            JSONObject(json)
        } catch (t: Throwable) {
            return Result.Refused("the reply was not JSON")
        }
        root.optString("refuse").takeIf { it.isNotBlank() }?.let { return Result.Refused(it) }
        val steps = root.optJSONArray("steps") ?: return Result.Refused("no steps")
        if (steps.length() == 0) return Result.Refused("empty plan")
        if (steps.length() > 12) return Result.Refused("plan too long for v1")
        for (i in 0 until steps.length()) {
            val step = steps.optJSONObject(i) ?: return Result.Refused("step $i is not an object")
            if (step.optJSONObject("action") == null) return Result.Refused("step $i has no action")
            if (step.optJSONObject("expect") == null) return Result.Refused("step $i has no expectation")
        }
        return Result.Parsed(steps.length())
    }

    sealed class Result {
        data class Parsed(val steps: Int) : Result()
        data class Refused(val reason: String) : Result()
    }

    companion object {
        const val MODEL = "llama-3.3-70b-versatile"
        const val VISION_MODEL = "llama-3.2-11b-vision-preview"
        const val ENDPOINT = "https://api.groq.com/openai/v1/chat/completions"
    }
}
