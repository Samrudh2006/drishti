package app.voiceagent.brain

import app.voiceagent.agent.Action
import app.voiceagent.agent.Expect
import app.voiceagent.agent.Plan
import app.voiceagent.agent.Step
import app.voiceagent.agent.Target

/**
 * A recipe is data plus a matcher: hand-written plan with slots. If the matcher is confident the
 * plan is produced with no model call at all, which is the fast path.
 */
interface Recipe {
    val id: String
    /** Canonical tokens (see Lexicon) that indicate this recipe. */
    val keywords: Set<String>
    val requiredSlots: Set<String>
    fun slots(raw: String, tokens: List<String>): Map<String, String>
    fun plan(slots: Map<String, String>, goal: String, language: String): Plan
}

object Packages {
    const val YOUTUBE_MUSIC = "com.google.android.apps.youtube.music"
    const val SPOTIFY = "com.spotify.music"
    const val WHATSAPP = "com.whatsapp"
    const val CLOCK_GOOGLE = "com.google.android.deskclock"
}

object Recipes {
    val all: List<Recipe> = listOf(PlaySong, SendMessage, SetAlarm, SetTimer, ReadScreen, LockPhone)

    // ---------- shared extraction ----------

    private val APP_WORDS = listOf("youtube", "yt", "music", "spotify", "whatsapp", "clock")

    fun appPackage(raw: String): String? {
        val r = raw.lowercase()
        return when {
            r.contains("spotify") -> Packages.SPOTIFY
            r.contains("youtube music") || r.contains("yt music") || r.contains("youtube") -> Packages.YOUTUBE_MUSIC
            r.contains("whatsapp") -> Packages.WHATSAPP
            r.contains("clock") -> Packages.CLOCK_GOOGLE
            else -> null
        }
    }

    fun strip(raw: String, drop: Set<String>): String =
        raw.split(Regex("[\\s,]+"))
            .filter { it.isNotBlank() }
            .filter { w -> !drop.contains(w.lowercase()) }
            .joinToString(" ")
            .trim()

    fun parseTime(raw: String): Pair<Int, Int>? {
        val r = raw.lowercase()
        Regex("(\\d{1,2})\\s*[:.]\\s*(\\d{2})\\s*(am|pm)?").find(r)?.let { m ->
            var h = m.groupValues[1].toInt()
            val min = m.groupValues[2].toInt()
            val ap = m.groupValues[3]
            if (ap == "pm" && h < 12) h += 12
            if (ap == "am" && h == 12) h = 0
            return h to min
        }
        Regex("(\\d{1,2})\\s*(am|pm)").find(r)?.let { m ->
            var h = m.groupValues[1].toInt()
            val ap = m.groupValues[2]
            if (ap == "pm" && h < 12) h += 12
            if (ap == "am" && h == 12) h = 0
            return h to 0
        }
        Regex("(\\d{1,2})\\s*(gantalaku|baje|o clock|oclock|గంటలకు|बजे)").find(r)?.let { m ->
            return m.groupValues[1].toInt() to 0
        }
        return null
    }

    fun parseMinutes(raw: String): Int? {
        val r = raw.lowercase()
        Regex("(\\d+)\\s*(minutes|minute|min|nimishalu|nimushalu|నిమిషాలు|मिनट)").find(r)?.let { m ->
            return m.groupValues[1].toInt()
        }
        Regex("(\\d+)\\s*(గంట|ghanta|hour)").find(r)?.let { m -> return m.groupValues[1].toInt() * 60 }
        return null
    }

    fun formatTime(hour: Int, minute: Int): String {
        val h12 = when {
            hour == 0 -> 12
            hour > 12 -> hour - 12
            else -> hour
        }
        val ap = if (hour < 12) "AM" else "PM"
        return "%d:%02d %s".format(h12, minute, ap)
    }

    // ---------- lock the phone ----------

    /**
     * A device action, gated like the other irreversible ones. GLOBAL_ACTION_LOCK_SCREEN is the
     * mechanism on API 28+; the verifier does not trust the call, it reads the screen state back.
     */
    object LockPhone : Recipe {
        override val id = "lock_phone"
        override val keywords = setOf("lock", "off")
        override val requiredSlots = emptySet<String>()

        override fun slots(raw: String, tokens: List<String>): Map<String, String> = emptyMap()

        override fun plan(slots: Map<String, String>, goal: String, language: String): Plan =
            Plan(
                goal = goal,
                language = language,
                packageHint = null,
                source = "recipe:lock_phone",
                steps = listOf(
                    Step(
                        1,
                        Action.Global("lock_screen"),
                        Expect.ScreenOff(),
                        irreversible = true,
                    ),
                ),
            )
    }

    // ---------- play a song ----------

    object PlaySong : Recipe {
        override val id = "play_song"
        override val keywords = setOf("play", "song", "music")
        override val requiredSlots = setOf("song")

        override fun slots(raw: String, tokens: List<String>): Map<String, String> {
            val drop = setOf(
                "play", "song", "music", "paata", "gana", "చేయి", "చేయండి", "chey", "cheyyi", "do",
                "lo", "లో", "mein", "on", "please", "dayachesi", "దయచేసి", "youtube", "yt", "spotify",
                "ప్లే", "వాయించు", "bajao", "चलाओ", "बजाओ", "మ్యూజిక్", "संगीत", "పాట", "गाना", "पर", "మీద",
            )
            val song = strip(raw, drop)
            return if (song.isBlank()) emptyMap() else mapOf("song" to song)
        }

        override fun plan(slots: Map<String, String>, goal: String, language: String): Plan {
            val song = slots["song"] ?: ""
            val pkg = Recipes.appPackage(goal) ?: Packages.YOUTUBE_MUSIC
            return Plan(
                goal = goal,
                language = language,
                packageHint = pkg,
                source = "recipe:play_song",
                steps = listOf(
                    Step(1, Action.Launch(pkg), Expect.PackageIs(pkg)),
                    Step(
                        2,
                        Action.Click(Target(text = "Search", matchMode = "contains")),
                        Expect.TextPresent("Search", "contains"),
                    ),
                    Step(
                        3,
                        Action.SetText(Target(viewId = "*:id/search_edit_text", text = "Search", matchMode = "contains"), song),
                        Expect.TextPresent(song, "fuzzy"),
                    ),
                    Step(
                        4,
                        Action.Click(Target(text = song, matchMode = "fuzzy")),
                        Expect.TextPresent(song, "fuzzy"),
                    ),
                ),
            )
        }
    }

    // ---------- send a message ----------

    object SendMessage : Recipe {
        override val id = "send_message"
        override val keywords = setOf("send", "message")
        override val requiredSlots = setOf("contact", "text")

        override fun slots(raw: String, tokens: List<String>): Map<String, String> {
            val words = raw.split(Regex("[\\s,]+")).filter { it.isNotBlank() }
            val toMarkers = setOf("ki", "to", "కి", "को", "ko")
            val contactIdx = words.indexOfFirst { toMarkers.contains(it.lowercase()) }
            val stop = setOf(
                "a", "an", "the", "message", "msg", "sandesham", "సందేశం", "संदेश", "మెసేజ్", "मेसेज",
                "text", "send", "to", "ki", "को", "కి", "pampu", "పంపు", "పంపండి", "भेजो", "भेज",
            )
            var contact = if (contactIdx >= 0) {
                words.take(contactIdx).lastOrNull { it.lowercase() !in stop } ?: ""
            } else ""
            if (contact.isBlank() && contactIdx >= 0) {
                contact = words.drop(contactIdx + 1).firstOrNull { it.lowercase() !in stop } ?: ""
            }
            if (contact.isBlank()) {
                val mIdx = words.indexOfFirst {
                    it.lowercase() in setOf("message", "msg", "sandesham", "సందేశం", "संदेश", "మెసేజ్", "मेसेज", "text")
                }
                if (mIdx >= 0) {
                    contact = words.take(mIdx).lastOrNull { it.lowercase() !in stop } ?: ""
                    if (contact.isBlank()) {
                        contact = words.drop(mIdx + 1).firstOrNull { it.lowercase() !in stop } ?: ""
                    }
                }
            }
            contact = contact.trim().removeSuffix("కి").removeSuffix("को").removeSuffix("ki").trim()
            val comma = raw.indexOf(',')
            val textMarkers = setOf("ani", "that", "saying", "cheppu", "చెప్పు", "చెప్పండి")
            var text = if (comma >= 0) raw.substring(comma + 1).trim() else ""
            if (text.isBlank()) {
                val textIdx = words.indexOfFirst { textMarkers.contains(it.lowercase()) && words.indexOf(it) > contactIdx }
                if (textIdx >= 0) text = words.drop(textIdx + 1).joinToString(" ")
            }
            text = text.split(Regex("\\s+")).filter { w ->
                w.lowercase() !in setOf("pampu", "send", "పంపు", "भेजो", "भेज")
            }.joinToString(" ").trim()
            val out = HashMap<String, String>()
            if (contact.isNotBlank()) out["contact"] = contact
            if (text.isNotBlank()) out["text"] = text.trim()
            return out
        }

        override fun plan(slots: Map<String, String>, goal: String, language: String): Plan {
            val contact = slots["contact"] ?: ""
            val text = slots["text"] ?: ""
            val pkg = Recipes.appPackage(goal) ?: Packages.WHATSAPP
            return Plan(
                goal = goal,
                language = language,
                packageHint = pkg,
                source = "recipe:send_message",
                steps = listOf(
                    Step(1, Action.Launch(pkg), Expect.PackageIs(pkg)),
                    Step(
                        2,
                        Action.Click(Target(text = "Search", matchMode = "contains")),
                        Expect.TextPresent("Search", "contains"),
                    ),
                    Step(
                        3,
                        Action.SetText(Target(viewId = "*:id/search_src_text", text = "Search", matchMode = "contains"), contact),
                        Expect.TextPresent(contact, "fuzzy"),
                    ),
                    Step(
                        4,
                        Action.Click(Target(text = contact, matchMode = "fuzzy")),
                        Expect.TextPresent(contact, "fuzzy"),
                    ),
                    Step(
                        5,
                        Action.SetText(Target(viewId = "*:id/entry", text = "Type a message", matchMode = "contains"), text),
                        Expect.TextPresent(text, "fuzzy"),
                        irreversible = true,
                    ),
                    Step(
                        6,
                        Action.Click(Target(viewId = "*:id/send", text = "Send", matchMode = "contains")),
                        Expect.TextPresent(text, "fuzzy"),
                        irreversible = true,
                    ),
                ),
            )
        }
    }

    // ---------- set an alarm ----------

    object SetAlarm : Recipe {
        override val id = "set_alarm"
        override val keywords = setOf("alarm")
        override val requiredSlots = setOf("time")

        override fun slots(raw: String, tokens: List<String>): Map<String, String> {
            val t = parseTime(raw) ?: return emptyMap()
            return mapOf("time" to formatTime(t.first, t.second), "hour" to t.first.toString(), "minute" to t.second.toString())
        }

        override fun plan(slots: Map<String, String>, goal: String, language: String): Plan {
            val time = slots["time"] ?: ""
            val pkg = Packages.CLOCK_GOOGLE
            return Plan(
                goal = goal,
                language = language,
                packageHint = pkg,
                source = "recipe:set_alarm",
                steps = listOf(
                    Step(1, Action.Launch(pkg), Expect.PackageIs(pkg)),
                    Step(2, Action.Click(Target(text = "Alarm", matchMode = "contains")), Expect.TextPresent("Alarm", "contains")),
                    Step(3, Action.Click(Target(text = "Add alarm", matchMode = "contains")), Expect.TextPresent("OK", "contains")),
                    Step(4, Action.SetText(Target(text = "Hour", matchMode = "contains"), slots["hour"] ?: ""), Expect.TextPresent(slots["hour"] ?: "", "contains")),
                    Step(5, Action.Click(Target(text = "OK", matchMode = "exact")), Expect.TextPresent(time, "contains")),
                ),
            )
        }
    }

    // ---------- set a timer ----------

    object SetTimer : Recipe {
        override val id = "set_timer"
        override val keywords = setOf("timer")
        override val requiredSlots = setOf("duration")

        override fun slots(raw: String, tokens: List<String>): Map<String, String> {
            val m = parseMinutes(raw) ?: return emptyMap()
            return mapOf("duration" to m.toString(), "label" to "$m min")
        }

        override fun plan(slots: Map<String, String>, goal: String, language: String): Plan {
            val minutes = slots["duration"] ?: ""
            val pkg = Packages.CLOCK_GOOGLE
            return Plan(
                goal = goal,
                language = language,
                packageHint = pkg,
                source = "recipe:set_timer",
                steps = listOf(
                    Step(1, Action.Launch(pkg), Expect.PackageIs(pkg)),
                    Step(2, Action.Click(Target(text = "Timer", matchMode = "contains")), Expect.TextPresent("Timer", "contains")),
                    Step(3, Action.SetText(Target(text = "Timer", matchMode = "contains"), minutes), Expect.TextPresent(minutes, "contains")),
                    Step(4, Action.Click(Target(text = "Start", matchMode = "contains")), Expect.TextPresent("Pause", "contains")),
                ),
            )
        }
    }

    // ---------- what is on my screen ----------

    object ReadScreen : Recipe {
        override val id = "read_screen"
        override val keywords = setOf("what", "screen", "read")
        override val requiredSlots = emptySet<String>()

        override fun slots(raw: String, tokens: List<String>): Map<String, String> = emptyMap()

        override fun plan(slots: Map<String, String>, goal: String, language: String): Plan =
            Plan(
                goal = goal,
                language = language,
                packageHint = null,
                source = "recipe:read_screen",
                steps = emptyList(),
            )
    }
}
