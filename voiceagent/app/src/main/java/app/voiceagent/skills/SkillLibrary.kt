package app.voiceagent.skills

import app.voiceagent.agent.Action
import app.voiceagent.agent.Expect
import app.voiceagent.agent.Target

/**
 * The skills that ship, plus the ones he adds. Built-ins are definitions like any other, so a sixth
 * skill is an entry in a list rather than a new branch in the agent.
 */
object SkillLibrary {

    val builtIn: List<Skill> = listOf(
        Skill(
            id = "open_app",
            name = "Open an app",
            builtIn = true,
            phrases = mapOf(
                "en" to listOf("open {app}", "launch {app}"),
                "te" to listOf("{app} తెరువు", "{app} ఓపెన్ చేయి"),
                "teng" to listOf("{app} open chey", "{app} theruvu"),
                "hi" to listOf("{app} खोलो"),
            ),
            steps = listOf(
                Skill.SkillStep(Action.Launch("{package}"), Expect.PackageIs("{package}")),
            ),
        ),
        Skill(
            id = "send_message",
            name = "Send a message",
            builtIn = true,
            phrases = mapOf(
                "en" to listOf("message {contact} that {text}", "send {contact} a message that {text}"),
                "te" to listOf("{contact} కి మెసేజ్ పంపు, {text}"),
                "teng" to listOf("{contact} ki message pampu, {text}"),
                "hi" to listOf("{contact} को मेसेज भेजो, {text}"),
            ),
            steps = listOf(
                Skill.SkillStep(Action.Launch("com.whatsapp"), Expect.PackageIs("com.whatsapp")),
                Skill.SkillStep(
                    Action.SetText(Target(text = "Type a message", matchMode = "contains"), "{text}"),
                    Expect.TextPresent("{text}", "fuzzy"),
                    irreversible = true,
                ),
                Skill.SkillStep(
                    Action.Click(Target(text = "Send", matchMode = "contains")),
                    Expect.TextPresent("{text}", "fuzzy"),
                    irreversible = true,
                ),
            ),
        ),
        Skill(
            id = "control_music",
            name = "Control music",
            builtIn = true,
            phrases = mapOf(
                "en" to listOf("play {song}", "pause the music", "next song"),
                "te" to listOf("{song} ప్లే చేయి", "పాట ఆపు"),
                "teng" to listOf("{song} play chey", "next song veyyi"),
                "hi" to listOf("{song} बजाओ", "गाना रोको"),
            ),
            steps = listOf(
                Skill.SkillStep(Action.Launch("com.google.android.apps.youtube.music"), Expect.PackageIs("com.google.android.apps.youtube.music")),
                Skill.SkillStep(
                    Action.Click(Target(text = "Search", matchMode = "contains")),
                    Expect.TextPresent("Search", "contains"),
                ),
                Skill.SkillStep(
                    Action.SetText(Target(viewId = "*:id/search_edit_text", text = "Search", matchMode = "contains"), "{song}"),
                    Expect.TextPresent("{song}", "fuzzy"),
                ),
            ),
        ),
        Skill(
            id = "toggle_setting",
            name = "Turn a setting on or off",
            builtIn = true,
            phrases = mapOf(
                "en" to listOf("turn on {setting}", "turn off {setting}"),
                "te" to listOf("{setting} ఆన్ చేయి", "{setting} ఆఫ్ చేయి"),
                "teng" to listOf("{setting} on chey", "{setting} off chey"),
                "hi" to listOf("{setting} चालू करो", "{setting} बंद करो"),
            ),
            steps = listOf(
                Skill.SkillStep(Action.Global("notifications"), Expect.ScreenChanged(0)),
            ),
        ),
        Skill(
            id = "call",
            name = "Call someone",
            builtIn = true,
            phrases = mapOf(
                "en" to listOf("call {contact}"),
                "te" to listOf("{contact} కి కాల్ చేయి"),
                "teng" to listOf("{contact} ki call chey"),
                "hi" to listOf("{contact} को कॉल करो"),
            ),
            steps = listOf(
                Skill.SkillStep(Action.Launch("com.android.dialer"), Expect.PackageIs("com.android.dialer")),
                Skill.SkillStep(
                    Action.SetText(Target(text = "Search", matchMode = "contains"), "{contact}"),
                    Expect.TextPresent("{contact}", "fuzzy"),
                    irreversible = true,
                ),
            ),
        ),
        Skill(
            id = "set_alarm",
            name = "Set an alarm",
            builtIn = true,
            phrases = mapOf(
                "en" to listOf("set an alarm for {time}", "wake me at {time}"),
                "te" to listOf("{time} కి అలారం పెట్టు"),
                "teng" to listOf("{time} ki alarm pettu"),
                "hi" to listOf("{time} का अलार्म लगाओ"),
            ),
            steps = listOf(
                Skill.SkillStep(Action.Launch("com.google.android.deskclock"), Expect.PackageIs("com.google.android.deskclock")),
                Skill.SkillStep(
                    Action.Click(Target(text = "Alarm", matchMode = "contains")),
                    Expect.TextPresent("Alarm", "contains"),
                ),
            ),
        ),
    )

    /** His own skills, loaded from app-private storage. A broken one is reported, never silently dropped. */
    class UserSkills(private val raw: List<String>) {
        fun parse(): Pair<List<Skill>, List<String>> {
            val skills = ArrayList<Skill>()
            val problems = ArrayList<String>()
            for (text in raw) {
                SkillCodec.decode(text).fold(
                    onSuccess = { skills.add(it.copy(builtIn = false)) },
                    onFailure = { problems.add(it.message ?: "a skill could not be read") },
                )
            }
            return skills to problems
        }
    }
}
