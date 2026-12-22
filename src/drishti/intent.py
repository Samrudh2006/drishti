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
* `greeting`    - hello, thanks, a name for the person you are talking to
* `dictation`   - text to keep, not an action
* `uncertain`   - say so and ask, do not guess
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

KINDS = ("instruction", "question", "aside", "greeting", "dictation", "uncertain")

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
    # The verbs an edit arrives in. "change <file> so that ..." is the commonest way a
    # person asks for a change and it was not an imperative here, so the sentence fell
    # through to the length rule below and came back as text to keep. Measured on the
    # macos runner: five edit tests refused with "That sounded like text to keep rather
    # than a task". rename, replace and fix were already here; these are their family.
    "change",
    "edit",
    "update",
    "modify",
    "refactor",
    "rewrite",
    "swap",
    "tidy",
    "clean",
    "sort",
    "correct",
    "adjust",
    "put",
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
    "read",
    "look",
    "listen",
    "watch",
    "say",
    "speak",
    "fill",
    "select",
    "hover",
    "drag",
    "drop",
    "enter",
    "submit",
    "skip",
    "shuffle",
    "repeat",
    "loop",
    "mute",
    "unmute",
    "increase",
    "decrease",
    "print",
    "attach",
    "insert",
    "replace",
    "sort",
    "filter",
    "rename",
    "launch",
    "quit",
    "toggle",
    "enable",
    "disable",
    "resize",
    "restore",
    "fullscreen",
    "screenshot",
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
    "chestunnava",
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
# Hello, thanks, and the words two Telugu friends open with. They are the shortest
# utterances a person says to an assistant and the ones a command grammar has no place
# for: "arey mawa" is not an instruction and must not become a task. Matched as whole
# words, never as substrings - "no" inside "Notepad" once made "open Notepad" read as
# thinking aloud, which is the one misreading that loses the product.
_GREETING_WORDS = (
    "hi",
    "hello",
    "hey",
    "yo",
    "hii",
    "hai",
    "good morning",
    "good afternoon",
    "good evening",
    "good night",
    "bye",
    "goodbye",
    "see you",
    "namaste",
    "namaskaram",
    "namaskara",
    "thanks",
    "thank you",
    "thankyou",
    "thx",
    "arey",
    "are",
    "rey",
    "ra",
    "mawa",
    "mowa",
    "bro",
    "dude",
    "machan",
    "నమస్కారం",
    "హాయ్",
    "नमस्ते",
    "धन्यवाद",
)
# Words that make a question one about Drishti rather than about the screen. "What are
# you doing" and "what did you just write" are answered from the session's own record;
# "what does this error say" is not, and still goes to the planner that can read it.
_ABOUT_ME = (
    "you",
    "your",
    "yourself",
    "ur",
    "nuvvu",
    "nuv",
    "meeru",
    "neevu",
    # Telugu puts the subject in the verb's ending, so these carry "you" without a
    # separate word: "em chestunnav" is "what are you doing".
    "chestunnav",
    "chestunnava",
    "chestunnaru",
    "chesav",
    "unnav",
)
# Words people put in front of an instruction that are not part of it. Skipped before
# the first word is read as the verb, so "ok open notepad" is still work.
_LEADING_FILLERS = ("ok", "okay", "so", "now", "then", "and", "hey", "mawa", "arey", "ra", "please")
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
    "for the record",
    "keep a note",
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


# One token: a quoted string, or anything with no space in it. A path, a URL and a file
# name are each one thing named, and this is what a person hears when they say them.
_TOKEN = re.compile(r""""[^"]*"|'[^']*'|\S+""")

# The shapes a named thing takes, for the one question that needs to touch the disk.
_NAMED_PATH = re.compile(
    r"(?:~?/|\.{1,2}/|[A-Za-z]:[\\/])[^\s\"']*"  # a path with a root
    r"|\b[\w.-]+\.(?:py|txt|csv|tsv|md|json|ya?ml|toml|ini|cfg|js|ts|jsx|tsx|html|css|sh|rs|go|java|c|cc|cpp|h|hpp|rb|php|sql|log)\b"
)


def _tokens(text: str) -> list[str]:
    """The text as tokens: a quoted string, a path or a URL is one token each.

    `_words` splits on every non-word character, so one path arrives as ten words - and
    a length rule fed that count called a nine-word instruction "long". Counting tokens
    is counting what was said.
    """
    return _TOKEN.findall(text)


def _paths_named(text: str) -> list[str]:
    """Every path or file name the text names, as written."""
    return [match.group(0).strip("\"',;:") for match in _NAMED_PATH.finditer(text)]


def _a_named_path_exists(text: str) -> bool:
    """Whether the text names a path that is on this disk right now.

    The strongest signal available and the cheapest to check: a sentence that names a
    file that exists is about that file. It is also the one signal that cannot be faked
    by a long note, which is what the length rule exists to catch.
    """
    for candidate in _paths_named(text):
        try:
            if Path(os.path.expanduser(candidate)).exists():
                return True
        except (OSError, ValueError):
            continue
    return False


# What a sentence that asks for something tends to carry, long or short.
_TASK_CONNECTIVES = (
    "so that",
    "so it",
    "and then",
    "then run",
    "instead of",
    "make it",
    "have it",
    "and make",
    "so the",
)


def _has_task_connective(lowered: str) -> bool:
    return any(_has_phrase(lowered, (phrase,)) for phrase in _TASK_CONNECTIVES)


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
    start = 0
    while start < len(words) - 1 and words[start] in _LEADING_FILLERS:
        start += 1
    first = words[start]
    if first in _IMPERATIVES:
        return True
    # "do that again" and "do it" are work; "does it work" and "did it work" are
    # questions, and only the demonstrative forms are taken as instructions here.
    if first == "do" and start + 1 < len(words) and words[start + 1] in ("that", "this", "it"):
        return True
    if _telugu_imperative(first) or first in _HINDI_IMPERATIVES:
        return True
    # Telugu and Tenglish put the verb last: "chrome open chey", "స్క్రీన్ షాట్ తీసుకో".
    return any(_telugu_imperative(word) or word in _HINDI_IMPERATIVES for word in words)


def _imperative_in_first_clause(raw: str) -> str:
    """The verb this sentence opens a clause with, before its first stop, or "".

    A verb is not always first: "the file app.py, change it so that ..." is a task with
    the verb second, and a boundary that only looked at the first word sent it to the
    length rule and out the other side as text to keep.

    It has to OPEN a clause, not merely appear in one. "nobody read past the second
    page" is a long note about reading, and a rule that took any verb anywhere in the
    first sentence would call it work - which trades one wrong answer for another.
    """
    # A full stop only ends the clause when a space follows it: "app.py" is one word,
    # and splitting there turned "the file app.py, change it" into "the file app".
    head = re.split(r"(?:[;!?]|\.(?=\s|$))", raw, maxsplit=1)[0]
    # Commas only: a colon is part of a path ("C:\\Users\\...").
    for segment in re.split(r",", head):
        words = _words(segment)
        start = 0
        while start < len(words) and words[start] in _LEADING_FILLERS:
            start += 1
        if start >= len(words):
            continue
        first = words[start]
        if first in _IMPERATIVES or _telugu_imperative(first) or first in _HINDI_IMPERATIVES:
            return first
    return ""


def _has_phrase(text: str, phrases: tuple[str, ...]) -> bool:
    """Whether one of these phrases is in `text` as whole words.

    Substring matching is what made "open Notepad" read as thinking aloud: the aside
    list holds "no", and "no" is inside "Notepad". A word boundary is the difference
    between a classifier that can be trusted with a task and one that cannot.
    """
    for phrase in phrases:
        if re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", text):
            return True
    return False


def _is_greeting(words: list[str], text: str) -> bool:
    """Whether the whole utterance is hello, thanks or a name for the person.

    Every word has to be one of them: "arey mawa" and "hi mawa" are greetings, and
    "open the file mawa" is not, because a greeting with work in it is work.
    """
    if not words:
        return False
    cleaned = text.strip().lower().strip(" .!,?")
    if cleaned in _GREETING_WORDS:
        return True
    # The phrase forms ("good morning", "thank you") are two words, so the utterance is
    # a greeting when what is left after removing them is nothing.
    rest = cleaned
    for phrase in sorted(_GREETING_WORDS, key=len, reverse=True):
        rest = re.sub(rf"(?<!\w){re.escape(phrase)}(?!\w)", " ", rest)
    return not rest.strip(" .!,?")


def about_the_assistant(text: str) -> bool:
    """Whether a question is about Drishti rather than about what is on the screen.

    "What are you doing" and "what did you just write" are answered from the session's
    own record. "What does this error say" is a question about the screen and belongs
    to the planner, which can read it - answering it from a sentence would be a guess.
    """
    return _has_phrase(text.lower(), _ABOUT_ME)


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
        # "do that again" and "do it" are work, and "does it work" is a question: only
        # the demonstrative forms are taken as instructions, and only here, before the
        # question-word list sends every "do ..." down the question path.
        if words[0] == "do" and len(words) > 1 and words[1] in ("that", "this", "it"):
            return Intent("instruction", 0.85, language, "it asks for the same thing again", clarify)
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

    # A greeting before an aside and before an imperative: "thanks" and "arey mawa" are
    # the shortest things a person says, and neither is a task.
    if _is_greeting(words, raw):
        return Intent("greeting", 0.9, language, "it is a greeting or an address", clarify)

    # An imperative outranks an aside. "ok open notepad" starts with a filler and is
    # still work, and the old order sent it down the aside path.
    if _starts_imperative(words, lowered):
        return Intent("instruction", 0.85, language, "it starts with an imperative verb", clarify)

    named_verb = _imperative_in_first_clause(raw)
    if named_verb:
        return Intent("instruction", 0.7, language, f"it names an action in its first clause: {named_verb!r}", clarify)

    tokens = _tokens(raw)
    if len(tokens) <= 4 and lowered.strip(" .!,") in _ASIDE_WORDS:
        return Intent("aside", 0.8, language, "it is a short filler phrase", clarify)

    if _has_phrase(lowered, _ASIDE_WORDS) and len(tokens) <= 6:
        return Intent("aside", 0.6, language, "it is thinking aloud", clarify)

    if len(tokens) >= 25:
        # Length alone is not evidence of anything. A long sentence that names a file
        # that is on this disk, or that says what the result should be, is the most
        # task-shaped thing a person says - and the rule that called it text to keep
        # told them their instruction was not one.
        if _a_named_path_exists(raw):
            return Intent("instruction", 0.6, language, "it is long and names a file that exists", clarify)
        if _has_task_connective(lowered):
            return Intent("instruction", 0.6, language, "it is long and says what the result should be", clarify)
        return Intent("dictation", 0.6, language, "it is long and has no imperative", clarify)

    # Nothing to go on. Saying so is the whole point of this module.
    return Intent("uncertain", 0.25, language, "no instruction, question or aside was recognised", clarify)


def should_act(intent: Intent) -> bool:
    """Only a confident instruction is acted on."""
    return intent.kind == "instruction" and intent.confidence >= 0.6


def is_conversation(what: Intent, text: str = "") -> bool:
    """Whether this utterance is answered as talk rather than run as a task.

    A greeting, thinking aloud, and a question about Drishti itself are conversation.
    A question about the screen is not: the planner can read the screen and answer it,
    and answering it from a sentence would be a guess about something nobody looked at.
    Doubt is never conversation - `uncertain` falls through to the task path - because
    an instruction answered with chat is the misreading that costs the product, and ten
    of those the other way cost far less.
    """
    if what.kind in ("greeting", "aside"):
        return True
    return what.kind == "question" and about_the_assistant(text or "")


# What a person says to overrule a refusal, exactly. Not fuzzy: "do it" after a
# confirmation is a confirmation, and a matcher that guessed would take it as one.
TAKE_IT_BACK = frozenset(
    {
        "do it",
        "do it.",
        "that was a task",
        "that's a task",
        "no, do it",
        "it was a task",
    }
)

# A bare "continue" resumes the task that stopped on the step cap. Exact sentences only:
# a continue buried in an instruction is that instruction, and treating it as a resume
# would throw away what the person actually asked for.
CONTINUE = frozenset(
    {
        "continue",
        "continue.",
        "carry on",
        "carry on.",
        "keep going",
        "keep going.",
        "go on",
        "go on.",
    }
)

_FORCED = re.compile(r"^\s*(?:do it|as a task)\s*:\s*(?P<rest>.+)$", re.IGNORECASE | re.DOTALL)


def forced(text: str) -> str | None:
    """The instruction in "do it: <anything>", or None when that is not the shape.

    The escape hatch for a verdict this module got wrong. It costs one regex and it is
    the only thing in here a person can use to insist.
    """
    match = _FORCED.match(text or "")
    if match is None:
        return None
    rest = match.group("rest").strip()
    return rest or None


def lane(text: str) -> str:
    """Which of the three outcomes an utterance takes: task, conversation, sentence.

    One function so the session, a test and a report cannot disagree about the
    boundary: `task` is work that is admitted, `conversation` is answered as talk, and
    `sentence` is text that is not acted on and says so. There is no fourth value, and
    no utterance ends in silence.
    """
    what = classify(text)
    if is_conversation(what, text):
        return "conversation"
    if what.kind == "dictation":
        return "sentence"
    return "task"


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
        return (
            "That sounded like text to keep rather than a task, so I have not acted on it."
            " Say 'do it' if it was a task and I will take it as one."
        )
    return intent.clarify
