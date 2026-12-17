"""Is this something to do, something to answer, or something to ignore?

The failure this exists for is real and was found by a tester: a rhetorical
question in the middle of a session - "why all this OBS?" - was treated as a
command and the agent clicked OBS. In Telugu and Tenglish questions are everywhere
in speech, so the gate runs before anything is queued, and when it cannot tell it
asks one short question in the user's own language instead of acting.

Four kinds and one honest non-answer:

* `instruction` - do this
* `question`    - answer this, never act on it
* `aside`       - thinking aloud, or talking to someone else
* `dictation`   - text to keep, not an action
* `uncertain`   - say so and ask, do not guess
"""

from __future__ import annotations

import re
from dataclasses import dataclass

KINDS = ("instruction", "question", "aside", "dictation", "uncertain")

# Imperatives that start a task, in the three ways this user talks.
_IMPERATIVES = (
    "open",
    "close",
    "click",
    "press",
    "tap",
    "go",
    "goto",
    "navigate",
    "search",
    "find",
    "type",
    "write",
    "send",
    "make",
    "create",
    "build",
    "generate",
    "fix",
    "run",
    "install",
    "uninstall",
    "download",
    "upload",
    "play",
    "pause",
    "resume",
    "stop",
    "start",
    "next",
    "previous",
    "scroll",
    "take",
    "save",
    "delete",
    "remove",
    "move",
    "copy",
    "paste",
    "add",
    "set",
    "turn",
    "switch",
    "check",
    "show",
    "tell",
    "explain",
    "summarise",
    "summarize",
    "translate",
    "schedule",
    "book",
    "reply",
    "forward",
    "archive",
    "share",
    "refresh",
    "reload",
    "zoom",
    "maximize",
    "minimise",
    "minimize",
    "try",
    "retry",
    "undo",
    "redo",
    "correct",
    "annotate",
    "circle",
    "highlight",
    "point",
    "draw",
    "trim",
    "join",
)
_TELUGU_IMPERATIVES = (
    "chey",
    "cheyyi",
    "cheyandi",
    "cheyyu",
    "pettu",
    "chudu",
    "chudandi",
    "teesko",
    "kottu",
    "marchu",
)
_HINDI_IMPERATIVES = (
    "karo",
    "kijiye",
    "kariye",
    "banao",
    "kholo",
    "band",
    "chalao",
    "dikhao",
    "bhejo",
    "bhejiye",
    "badlo",
    "badliye",
    "dabao",
    "dabaiye",
    "dekho",
    "dekhiye",
    "khojo",
    "khojiye",
    "hatao",
    "hataiye",
    "roko",
    "rokiye",
    "daalo",
    "daaliye",
    "maro",
    "shuru",
    "saaf",
)

_HINDI_SCRIPT_IMPERATIVES = frozenset(
    {
        "\u0915\u0930\u094b",
        "\u0915\u0930",
        "\u0915\u0940\u091c\u093f\u090f",
        "\u0915\u0930\u093f\u090f",
        "\u0915\u0930\u0928\u093e",
        "\u0916\u094b\u0932\u094b",
        "\u0916\u094b\u0932\u093f\u090f",
        "\u092c\u0902\u0926",
        "\u092d\u0947\u091c\u094b",
        "\u092d\u0947\u091c\u093f\u090f",
        "\u0932\u094b",
        "\u0932\u0940\u091c\u093f\u090f",
        "\u0926\u0947\u0916\u094b",
        "\u0926\u0947\u0916\u093f\u090f",
        "\u0926\u093f\u0916\u093e\u0913",
        "\u0926\u093f\u0916\u093e\u0907\u090f",
        "\u0916\u094b\u091c\u094b",
        "\u0916\u094b\u091c\u093f\u090f",
        "\u0926\u092c\u093e\u0913",
        "\u0926\u092c\u093e\u0907\u090f",
        "\u092e\u093e\u0930\u094b",
        "\u092c\u0926\u0932\u094b",
        "\u092c\u0926\u0932\u093f\u090f",
        "\u0921\u093e\u0932\u094b",
        "\u0921\u093e\u0932\u093f\u090f",
        "\u0936\u0941\u0930\u0942",
        "\u0930\u094b\u0915\u094b",
        "\u0930\u094b\u0915\u093f\u090f",
        "\u0930\u0941\u0915\u094b",
        "\u0930\u0941\u0915\u093f\u090f",
        "\u0939\u091f\u093e\u0913",
        "\u0939\u091f\u093e\u0907\u090f",
        "\u0938\u093e\u092b\u093c",
        "\u091a\u0932\u093e\u0913",
        "\u091a\u0932\u093e\u0907\u090f",
    }
)

# Telugu in its own script. Telugu is verb-final and marks the instruction in the verb's
# ending rather than in a particle, so these are the imperative forms a person says, stem
# by stem: the familiar one and the polite -ండి one, which is the same command.
_TELUGU_SCRIPT_IMPERATIVES = frozenset(
    {
        # do - the light verb that turns any English verb into a Telugu command
        "చెయ్",
        "చేయ్",
        "చెయ్యి",
        "చేయి",
        "చేయు",
        "చేయండి",
        "చేయ్యండి",
        "చేసుకో",
        "చేసుకోండి",
        # take (a screenshot, a copy)
        "తీసుకో",
        "తీస్కో",
        "తీసుకోండి",
        # look, see, show
        "చూడు",
        "చూడండి",
        "చూసుకో",
        "చూసుకోండి",
        "చూపించు",
        "చూపించండి",
        # put, hit (press), change
        "పెట్టు",
        "పెట్టండి",
        "కొట్టు",
        "కొట్టండి",
        "మార్చు",
        "మార్చండి",
        # send, search
        "పంపు",
        "పంపండి",
        "పంపించు",
        "పంపించండి",
        "వెతుకు",
        "వెతకండి",
        "వెతుకండి",
        # delete, close, open
        "తీసెయ్యి",
        "తీసేయండి",
        "తొలగించు",
        "తొలగించండి",
        "మూసేయి",
        "మూసేయండి",
        "తెరవు",
        "తెరవండి",
        # start, stop, wait
        "మొదలుపెట్టు",
        "మొదలుపెట్టండి",
        "ఆపు",
        "ఆపండి",
        "ఆగు",
        "ఆగండి",
        "రుకో",
        "రుకోండి",
    }
)

# A refusal is not an instruction, and Telugu marks it in the verb's ending: తీసుకోకు holds
# the positive తీసుకో inside it and says the opposite. The negative forms are therefore
# checked before the imperative, in script and in the Latin spellings people use.
_NEGATIONS = frozenset(
    {
        # script
        "చెయ్యకు",
        "చేయకు",
        "చెయ్యకండి",
        "చేయకండి",
        "చేయవద్దు",
        "ఆపకు",
        "ఆపకండి",
        "తీసుకోకు",
        "తీసుకోకండి",
        "ముట్టుకోకు",
        "ముట్టుకోకండి",
        "తెరవకు",
        "మూయకు",
        "పంపకు",
        "మార్చకు",
        "వద్దు",
        # Hindi: \u092e\u0924 before the verb is the prohibition, not a suffix
        "\u092e\u0924",
        "mat",
        # Latin letters
        "cheyyaku",
        "cheyakku",
        "cheyakandi",
        "cheyavaddu",
        "cheyoddu",
        "aapaku",
        "aapakku",
        "aapakandi",
        "teesukoku",
        "thisukoku",
        "vaddu",
        "oddu",
        # from the language-to-planner patch: the spellings it already refused, and the
        # English ones. One set, no duplicates, checked once before the imperative.
        "vaddhu",
        "vaddoo",
        "vadhu",
        "cheyaku",
        "don't",
        "dont",
        "never",
    }
)
_TELUGU_ROMAN_EXTRA = (
    "teesuko",
    "thisko",
    "thisuko",
    "pampu",
    "pampandi",
    "pampinchu",
    "chei",
    "cheyyandi",
    "choodu",
    "chudandi",
    "vetuku",
    "vetakandi",
    "teeseyyi",
    "teeseyyandi",
    "mooseyyi",
    "mooseyyandi",
    "teravu",
    "teravandi",
    "chupinchu",
    "chupinchandi",
    "modalu",
    "aapu",
    "aapandi",
    "aagu",
    "agandi",
    "ruko",
    "rukondi",
)

# Everyday Telugu in Latin letters that is not a verb: the small words that make a
# sentence Telugu even when every content word is English ("weather chudu, Delhi
# lo"). Without them a mixed sentence is labelled English and answered in English.
_TELUGU_COMMON = (
    "lo",
    "ki",
    "ku",
    "naa",
    "naaku",
    "naku",
    "ante",
    "ayyindi",
    "undi",
    "unnayi",
    "chuddam",
    "enti",
    "emiti",
    "em",
    "kaavali",
    "kavali",
    "chey",
    "cheyyi",
    "cheyandi",
    "chestunna",
    "avunu",
    "kadha",
    "sare",
    "ippudu",
    "akkada",
    "ikkada",
    "ekkada",
    "enduku",
    "ela",
    "ayipoyindi",
)

_QUESTION_STARTS = (
    "why",
    "what",
    "how",
    "when",
    "where",
    "who",
    "which",
    "whose",
    "is",
    "are",
    "was",
    "were",
    "do",
    "does",
    "did",
    "can",
    "could",
    "should",
    "would",
    "will",
    "shall",
    "am",
)
_TELUGU_QUESTION_WORDS = (
    "emi",
    "enti",
    "emiti",
    "enduku",
    "endhuku",
    "ela",
    "elaa",
    "ekkada",
    "evaru",
    "enta",
    "ennalu",
    "kadha",
    "kada",
    "kadaa",
    "avutundi",
    "avtundi",
    "undi",
    "untundi",
    "chestunnav",
    "chestunnaru",
    "chesav",
    "ayyindi",
    "ayipoyindi",
)
_HINDI_QUESTION_WORDS = ("kya", "kyun", "kyu", "kaise", "kahan", "kaun", "kitna", "kab")
_HINDI_ROMAN = ("kya", "kyun", "kaise", "kahan", "kaun", "nahi", "theek", "hai", "raha", "karo", "kijiye")
_QUESTION_SCRIPT = ("ఏమిటి", "ఎందుకు", "ఎలా", "ఎక్కడ", "ఎవరు", "ఎంత", "क्या", "क्यों", "कैसे", "कहाँ", "कौन")

_ASIDE_WORDS = (
    "hmm",
    "hmmm",
    "ok",
    "okay",
    "wait",
    "hold on",
    "ante",
    "chuddam",
    "chudham",
    "let me think",
    "never mind",
    "nevermind",
    "leave it",
    "nothing",
    "no",
    "yeah",
    "yes",
    "haan",
    "avunu",
    "sare",
    "theek hai",
    "thik hai",
    "thanks",
    "thank you",
)
_DICTATION_WORDS = (
    "note this",
    "note down",
    "write this down",
    "type this",
    "dictate",
    "remember this",
    "keep this",
    "save this text",
    "record this",
)

_TELUGU_SCRIPT = re.compile(r"[\u0c00-\u0c7f]")
_DEVANAGARI = re.compile(r"[\u0900-\u097f]")

CLARIFY = {
    "en": "Was that something you want me to do, or were you asking?",
    "tenglish": "Adi cheyyamanta cheppara, leda adigutunnara?",
    "te": "అది చేయమంటున్నారా, లేదా అడుగుతున్నారా?",
    "hi": "क्या यह करना है, या सिर्फ़ पूछ रहे हैं?",
}


@dataclass(frozen=True)
class Intent:
    kind: str
    confidence: float
    language: str
    reason: str
    clarify: str = ""

    @property
    def actionable(self) -> bool:
        return self.kind == "instruction"

    def line(self) -> str:
        return f"{self.kind} ({self.confidence:.2f}, {self.language}): {self.reason}"


def detect_language(text: str) -> str:
    """Telugu, Hindi, Tenglish (Telugu in Latin letters) or English."""
    if _TELUGU_SCRIPT.search(text):
        return "te"
    if _DEVANAGARI.search(text):
        return "hi"
    # Words, not whitespace-separated tokens: "chudu," carries its comma and
    # would never match "chudu".
    words = _words(text)
    telugu = set(_TELUGU_QUESTION_WORDS) | set(_TELUGU_IMPERATIVES) | set(_TELUGU_COMMON)
    if any(word in telugu for word in words):
        return "tenglish"
    if any(word in _HINDI_ROMAN for word in words):
        return "hi"
    return "en"


def _media_command(text: str) -> object | None:
    """Media parsing, imported lazily so this module stays usable on its own."""
    try:
        from .media import parse as parse_media
    except Exception:  # pragma: no cover - media is always importable in practice
        return None
    return parse_media(text)


# Latin letters as they are typed, and the two scripts this user speaks in. A word in
# Telugu or Devanagari script is a word: dropping it here means no list below can ever
# see it, which is what made every Telugu-script command score uncertain.
_WORD = re.compile(r"[a-z']+|[\u0c00-\u0c7f]+|[\u0900-\u097f]+")


def _words(text: str) -> list[str]:
    return _WORD.findall(text.lower())


def _telugu_imperative(word: str) -> bool:
    """A Telugu or Hindi imperative, in script or in Latin letters."""
    return (
        word in _TELUGU_SCRIPT_IMPERATIVES
        or word in _TELUGU_IMPERATIVES
        or word in _TELUGU_ROMAN_EXTRA
        or word in _HINDI_SCRIPT_IMPERATIVES
    )


def _negated(words: list[str]) -> str:
    """The word that refuses the request, if there is one: the ending beats the stem."""
    return next((word for word in words if word in _NEGATIONS), "")


def refusal_word(text: str) -> str:
    """The word in `text` that refuses the request, or "" when there is none.

    The same list this module classifies on, for the lanes that act without asking it
    first: the instant lane puts a Telugu command's verb last, so "scroll chey vaddu"
    carries a whole command and the word that cancels it, and running it would do the
    one thing the person said not to.
    """
    return _negated(_words(text or ""))


def _starts_imperative(words: list[str], lowered: str) -> bool:
    if not words:
        return False
    first = words[0]
    if first in _IMPERATIVES:
        return True
    if _telugu_imperative(first) or first in _HINDI_IMPERATIVES:
        return True
    # Telugu and Tenglish put the verb last: "chrome open chey", "స్క్రీన్ షాట్ తీసుకో".
    return any(_telugu_imperative(word) or word in _HINDI_IMPERATIVES for word in words)


def classify(text: str) -> Intent:
    """What kind of utterance this is, and how sure the answer is."""
    raw = (text or "").strip()
    language = detect_language(raw)
    clarify = CLARIFY.get(language, CLARIFY["en"])
    if not raw:
        return Intent("uncertain", 0.0, language, "empty utterance", clarify)

    lowered = raw.lower()
    words = _words(raw)
    negation = _negated(words)
    if negation:
        # Before the imperative check: "chrome open chey vaddu" starts with an
        # imperative and means the opposite, and acting on it is the one mistake
        # this gate exists to prevent.
        return Intent("aside", 0.9, language, f"it is a refusal: '{negation}' negates the request", clarify)
    question_mark = "?" in raw

    # A question mark is the strongest signal there is.
    if question_mark:
        return Intent("question", 0.95, language, "it ends with a question mark", clarify)

    if any(phrase in lowered for phrase in _DICTATION_WORDS):
        return Intent("dictation", 0.9, language, "it asks to keep text", clarify)

    if words and words[0] in _QUESTION_STARTS:
        return Intent("question", 0.85, language, f"it starts with {words[0]!r}", clarify)

    if any(script in raw for script in _QUESTION_SCRIPT):
        return Intent("question", 0.85, language, "it uses a question word", clarify)

    if any(word in _TELUGU_QUESTION_WORDS for word in words):
        return Intent("question", 0.8, language, "it uses a Telugu question word", clarify)

    if any(word in _HINDI_QUESTION_WORDS for word in words):
        return Intent("question", 0.8, language, "it uses a Hindi question word", clarify)

    # A recognised media command is something to do even when it has no verb:
    # "volume up" and "mute" are noun phrases, and both must reach the transport
    # instead of falling through to "uncertain".
    media = _media_command(raw)
    if media is not None and getattr(media, "action", "") != "now":
        return Intent("instruction", 0.9, language, "it is a media command", clarify)

    if len(words) <= 4 and lowered.strip(" .!,") in _ASIDE_WORDS:
        return Intent("aside", 0.8, language, "it is a short filler phrase", clarify)

    if any(phrase in lowered for phrase in _ASIDE_WORDS) and len(words) <= 6:
        return Intent("aside", 0.6, language, "it is thinking aloud", clarify)

    negation = _negated(words)
    if negation:
        # Before the imperative check: "chrome open chey vaddu" starts with an imperative
        # and is a refusal, and so is a negative ending over a positive stem.
        return Intent(
            "aside", 0.9, language, f"it is a refusal: {negation!r} negates the request", clarify
        )

    if _starts_imperative(words, lowered):
        return Intent("instruction", 0.85, language, "it starts with an imperative verb", clarify)

    if len(words) >= 25:
        return Intent("dictation", 0.6, language, "it is long and has no imperative", clarify)

    # Nothing to go on. Saying so is the whole point of this module.
    return Intent("uncertain", 0.25, language, "no instruction, question or aside was recognised", clarify)


def should_act(intent: Intent) -> bool:
    """Only a confident instruction is acted on."""
    return intent.kind == "instruction" and intent.confidence >= 0.6


def refusal(intent: Intent) -> str:
    """What to say instead of acting, in the user's language."""
    if intent.kind == "question":
        return {
            "en": "That sounded like a question, so I have not done anything with it.",
            "tenglish": "Adi prashna laa undi, so nenu emi cheyyaledu.",
            "te": "అది ప్రశ్నలా ఉంది, అందుకే ఏమీ చేయలేదు.",
            "hi": "यह सवाल लगा, इसलिए कुछ नहीं किया।",
        }.get(intent.language, "That sounded like a question, so I have not done anything with it.")
    if intent.kind == "aside":
        return {
            "en": "I heard that as thinking aloud, so I am not acting on it.",
            "tenglish": "Adi alochana laa vinipinchindi, so cheyyatledu.",
            "te": "అది ఆలోచనలా అనిపించింది, అందుకే చేయట్లేదు.",
            "hi": "यह सोचना लगा, इसलिए कर नहीं रहा।",
        }.get(intent.language, "I heard that as thinking aloud, so I am not acting on it.")
    if intent.kind == "dictation":
        return "That sounded like text to keep rather than a task, so I have not acted on it."
    return intent.clarify
