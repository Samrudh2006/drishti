package app.voiceagent.voice

/**
 * Tenglish is normalised, not given a second model: Latin transliteration and Telugu/Devanagari
 * script map onto the same canonical tokens, so one intent matcher serves all four inputs.
 * This is data. Grow it every time a command is misread.
 */
object Lexicon {
    val entries: Map<String, List<String>> = mapOf(
        "open" to listOf("open", "therava", "theruvu", "తెరువు", "తెరవు", "తెరవండి", "ఓపెన్", "khol", "kholo", "खोलो", "खोल", "openchenu"),
        "play" to listOf("play", "ప్లే", "వాయించు", "playchey", "playcheyyi", "bajao", "बजाओ", "चलाओ"),
        "send" to listOf("send", "pampu", "pampinchu", "pampandi", "పంపు", "పంపండి", "भेजो", "भेज", "bhejo"),
        "message" to listOf("message", "msg", "sandesham", "సందేశం", "संदेश", "text"),
        "alarm" to listOf("alarm", "alarmu", "అలారం", "अलार्म"),
        "timer" to listOf("timer", "టైమర్", "टाइमर"),
        "song" to listOf("song", "paata", "పాట", "गाना", "gana"),
        "music" to listOf("music", "మ్యూజిక్", "संगीत"),
        "screen" to listOf("screen", "స్క్రీన్", "स्क्रीन"),
        "read" to listOf("read", "chudu", "చూడు", "చూపించు", "batao", "बताओ"),
        "what" to listOf("what", "enti", "ఏంటి", "ఏమి", "kya", "क्या"),
        "on" to listOf("on", "ఆన్", "चालू", "chalu"),
        "off" to listOf("off", "ఆఫ్", "बंद", "band"),
        "set" to listOf("set", "pettu", "pettandi", "పెట్టు", "लगाओ", "lagao", "सेट"),
        "minutes" to listOf("minutes", "minute", "min", "nimishalu", "నిమిషాలు", "मिनट"),
        "to" to listOf("to", "ki", "కి", "को", "ko"),
        "in" to listOf("lo", "లో", "में", "mein"),
        "do" to listOf("chey", "cheyyi", "cheyandi", "చేయి", "చేయండి", "karo", "करो"),
        "please" to listOf("please", "dayachesi", "దయచేసి", "कृपया"),
        "at" to listOf("at", "gantalaku", "గంటలకు", "बजे", "baje"),
        "lock" to listOf("lock", "లాక్", "लॉक", "lockchey", "lockcheyyi", "lockpettu"),
    )

    private val reverse: Map<String, String> = buildMap {
        for ((canonical, forms) in Lexicon.entries) for (f in forms) put(f, canonical)
    }

    fun canonical(token: String): String? = reverse[token]

    fun isTeluguWord(token: String): Boolean = entries.values.any { it.contains(token) } && reverse[token] != null
}
