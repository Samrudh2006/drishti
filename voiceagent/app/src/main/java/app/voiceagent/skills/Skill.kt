package app.voiceagent.skills

import app.voiceagent.agent.Action
import app.voiceagent.agent.Expect
import app.voiceagent.agent.Plan
import app.voiceagent.agent.Step
import app.voiceagent.agent.Target
import org.json.JSONArray
import org.json.JSONObject

/**
 * A skill is a definition, not code: phrases per language, and a step list where every step says
 * what to do and how to check it happened. A skill whose step has no check is refused at load,
 * because a skill that reports success without verifying is the failure this product exists to
 * avoid.
 */
data class Skill(
    val id: String,
    val name: String,
    val phrases: Map<String, List<String>>,
    val steps: List<SkillStep>,
    val builtIn: Boolean = false,
) {
    data class SkillStep(
        val action: Action,
        val expect: Expect,
        val irreversible: Boolean = false,
        val say: String? = null,
    )

    fun plan(goal: String, language: String): Plan = Plan(
        goal = goal,
        language = language,
        packageHint = (steps.firstOrNull()?.action as? Action.Launch)?.packageName,
        steps = steps.mapIndexed { index, step ->
            Step(
                id = index + 1,
                action = step.action,
                expect = step.expect,
                say = step.say,
                irreversible = step.irreversible,
            )
        },
        source = "skill:$id",
    )
}

object SkillCodec {

    /** Refuses anything it cannot check: a missing expectation is a hard error, not a default. */
    fun decode(text: String): Result<Skill> {
        val root = try {
            JSONObject(text)
        } catch (t: Throwable) {
            return Result.failure(IllegalArgumentException("skill is not JSON"))
        }
        val id = root.optString("id")
        if (id.isBlank()) return Result.failure(IllegalArgumentException("skill has no id"))
        val stepsJson = root.optJSONArray("steps") ?: return Result.failure(IllegalArgumentException("skill $id has no steps"))
        if (stepsJson.length() == 0) return Result.failure(IllegalArgumentException("skill $id has no steps"))
        val steps = ArrayList<Skill.SkillStep>(stepsJson.length())
        for (i in 0 until stepsJson.length()) {
            val stepJson = stepsJson.optJSONObject(i) ?: return Result.failure(IllegalArgumentException("skill $id step $i is not an object"))
            val expectJson = stepJson.optJSONObject("expect")
                ?: return Result.failure(IllegalArgumentException("skill $id step $i has no expectation"))
            val action = decodeAction(stepJson.optJSONObject("action"))
                ?: return Result.failure(IllegalArgumentException("skill $id step $i has an unknown action"))
            val expect = decodeExpect(expectJson)
                ?: return Result.failure(IllegalArgumentException("skill $id step $i has an unknown expectation"))
            steps.add(
                Skill.SkillStep(
                    action = action,
                    expect = expect,
                    irreversible = stepJson.optBoolean("irreversible", false),
                    say = stepJson.optString("say").takeIf { it.isNotBlank() },
                ),
            )
        }
        val phrasesJson = root.optJSONObject("phrases") ?: JSONObject()
        val phrases = HashMap<String, List<String>>()
        for (key in phrasesJson.keys()) {
            val arr = phrasesJson.optJSONArray(key) ?: continue
            phrases[key] = (0 until arr.length()).map { arr.optString(it) }.filter { it.isNotBlank() }
        }
        return Result.success(
            Skill(
                id = id,
                name = root.optString("name", id),
                phrases = phrases,
                steps = steps,
                builtIn = root.optBoolean("builtIn", false),
            ),
        )
    }

    fun encode(skill: Skill): String = JSONObject()
        .put("id", skill.id)
        .put("name", skill.name)
        .put("builtIn", skill.builtIn)
        .put("phrases", JSONObject().apply {
            for ((language, list) in skill.phrases) put(language, JSONArray(list))
        })
        .put("steps", JSONArray().apply {
            for (step in skill.steps) {
                put(
                    JSONObject()
                        .put("action", encodeAction(step.action))
                        .put("expect", encodeExpect(step.expect))
                        .put("irreversible", step.irreversible)
                        .apply { step.say?.let { put("say", it) } },
                )
            }
        })
        .toString()

    private fun decodeAction(json: JSONObject?): Action? {
        if (json == null) return null
        return when (json.optString("type")) {
            "launch" -> Action.Launch(json.optString("package"))
            "click" -> Action.Click(Target(text = json.optString("text"), matchMode = json.optString("matchMode", "contains")))
            "set_text" -> Action.SetText(
                Target(text = json.optString("target"), matchMode = json.optString("matchMode", "contains")),
                json.optString("text"),
            )
            "global" -> Action.Global(json.optString("name"))
            "scroll" -> Action.Scroll(null, json.optString("direction", "forward"))
            else -> null
        }
    }

    private fun encodeAction(action: Action): JSONObject = when (action) {
        is Action.Launch -> JSONObject().put("type", "launch").put("package", action.packageName)
        is Action.Click -> JSONObject().put("type", "click").put("text", action.target.text ?: "").put("matchMode", action.target.matchMode)
        is Action.SetText -> JSONObject().put("type", "set_text").put("target", action.target.text ?: "").put("text", action.text)
        is Action.Global -> JSONObject().put("type", "global").put("name", action.name)
        is Action.Scroll -> JSONObject().put("type", "scroll").put("direction", action.direction)
        else -> JSONObject().put("type", "unknown")
    }

    private fun decodeExpect(json: JSONObject): Expect? = when (json.optString("type")) {
        "text_present" -> Expect.TextPresent(json.optString("value"), json.optString("mode", "contains"))
        "text_absent" -> Expect.TextAbsent(json.optString("value"))
        "package_is" -> Expect.PackageIs(json.optString("package"))
        "screen_off" -> Expect.ScreenOff()
        "screen_changed" -> Expect.ScreenChanged(json.optLong("fromSeq", 0))
        "field_value" -> Expect.FieldValue(Target(text = json.optString("target")), json.optString("value"))
        else -> null
    }

    private fun encodeExpect(expect: Expect): JSONObject = when (expect) {
        is Expect.TextPresent -> JSONObject().put("type", "text_present").put("value", expect.value).put("mode", expect.mode)
        is Expect.TextAbsent -> JSONObject().put("type", "text_absent").put("value", expect.value)
        is Expect.PackageIs -> JSONObject().put("type", "package_is").put("package", expect.packageName)
        is Expect.ScreenOff -> JSONObject().put("type", "screen_off")
        is Expect.ScreenChanged -> JSONObject().put("type", "screen_changed").put("fromSeq", expect.fromSeq)
        is Expect.FieldValue -> JSONObject().put("type", "field_value").put("target", expect.target.text ?: "").put("value", expect.value)
        is Expect.CountAtLeast -> JSONObject().put("type", "count_at_least").put("n", expect.n)
        is Expect.ToggleState -> JSONObject().put("type", "toggle_state").put("on", expect.on)
    }
}
