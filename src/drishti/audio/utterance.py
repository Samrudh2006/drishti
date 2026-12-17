"""What a push-to-talk recording asks for, before anything is planned.

Three questions, all about one recording and none of them needing a model:

  heard_speech(pcm, rate)   is there a loud enough moment in it at all? Silence is
                            not transcribed and not sent to a cloud service.
  clean_transcript(text)    what a person actually said, once the noise tags a
                            recogniser writes for itself ("[BLANK_AUDIO]", "(coughs)",
                            "music note") are gone.
  is_stop(text)             is the whole utterance one of the ways people say stop?
                            If so the session stops the running task rather than
                            starting a new one.

A stop word is the whole utterance: "stop" is a stop, "stop the timer" is a task, and
that distinction is the whole reason this module exists rather than a substring test.
"""

from __future__ import annotations

import re
import unicodedata

from .vad import rms_dbfs

# Quieter than this in every 30 ms window is silence: far below speech from any
# microphone (about -40 to -15 dBFS), so a quiet speaker still gets through. A noisy
# room does too, and the transcript check is what catches that.
SILENCE_DBFS = -55.0
WINDOW_S = 0.03

# The tags a recogniser writes for what it heard but a person did not say:
# [BLANK_AUDIO], [ Silence ], (coughs), (music), *laughs*, and the music notes.
_NOISE_TAGS = re.compile(r"\[[^\]]*\]|\([^)]*\)|\*[^*]*\*|[\u266a\u266b]+")

# The ways people say stop, in the languages this product is used in. Whole
# utterances only, which is what is_stop checks.
_STOP_WORDS = {
    # English
    "stop",
    "stop it",
    "stop now",
    "stop that",
    "stop stop",
    "cancel",
    "cancel that",
    "cancel it",
    "abort",
    "halt",
    "never mind",
    "nevermind",
    "freeze",
    # Telugu - the words a Telugu speaker says to stop a recording
    "ఆపు",
    "ఆపండి",
    "ఆగు",
    "ఆగండి",
    "రుకో",
    "రుకోండి",
    "చాలు",
    "aapu",
    "aapandi",
    "aagu",
    "agandi",
    "ruko",
    "rukondi",
    # French
    "arrête",
    "arrete",
    "arrêtez",
    "arretez",
    "arrête-toi",
    "arrête toi",
    "arrête ça",
    "stoppe",
    "annule",
    "annuler",
    # Spanish, Portuguese
    "para",
    "pare",
    "detente",
    "alto",
    "cancela",
    "basta",
    "parar",
    # German
    "stopp",
    "abbrechen",
    "aufhören",
    "hör auf",
    # Arabic (with and without the article and hamza forms)
    "توقف",
    "وقف",
    "قف",
    "أوقف",
    "اوقف",
    "كفى",
    "إلغاء",
    "الغاء",
    "ألغ",
    "الغ",
    # Telugu, the language this product is for. The imperative and the polite form
    # are both here: ఆపు and ఆపండి are the same stem with a different ending, and both
    # are ways a person says stop. The Latin spellings are here for Tenglish, which is
    # how he actually speaks and how a recogniser often hands it back.
    "aagandi",
    "chaalu",
    # Hindi, Chinese, Japanese, Korean, Russian
    "रुको",
    "रुकिए",
    "रुकिये",
    "बंद करो",
    "बंद कीजिए",
    "रुक जाओ",
    "停",
    "停止",
    "停下",
    "别动",
    "取消",
    "止めて",
    "やめて",
    "ストップ",
    "止まれ",
    "멈춰",
    "그만",
    "정지",
    "стоп",
    "остановись",
    "хватит",
    "отмена",
}

# The words people put around a command rather than in it: "please stop", "ok stop",
# "stop please". Stripped from the ends only, so "stop the timer" keeps its verb.
_POLITE = (
    r"hey|ok|okay|please|pls|drishti|sir|s'il te plait|por favor|bitte|"
    r"దయచేసి|సార్|dayachesi|कृपया|\u0645\u0646 \u0641\u0636\u0644\u0643"
)
_LEAD = re.compile(rf"^(?:(?:{_POLITE})\s+)+")
_TRAIL = re.compile(rf"(?:\s+(?:{_POLITE}))+$")

# A negated stop is not a stop: "don't stop" asks for the opposite. Whole words first,
# then the endings, because Telugu and Hindi build the negative into the verb: ఆపకండి
# and ఆపవద్దు share the stem of ఆపు, and the ending is what makes them mean "do not".
# The ending wins over the stem, which is the rule these languages themselves use.
_NEGATIONS = frozenset(
    {
        # English
        "don't",
        "dont",
        "do not",
        "not",
        "never",
        # Hindi
        "मत",
        "ना",
        "नहीं",
        # Telugu, as separate words
        "వద్దు",
        "లేదు",
        "కాదు",
        # Tenglish, as separate words
        "vaddu",
        "vaddhu",
        "ledu",
        "kaadu",
    }
)
_NEGATED_ENDINGS = (
    # Telugu: ఆపకండి, ఆపవద్దు, ఆపకూడదు
    "కండి",
    "కూడదు",
    # Tenglish spellings of the same endings
    "kandi",
    "koodadhu",
)

# How many times one stop word may be repeated and still be a single utterance:
# "stop stop", "arrete arrete". Beyond that it is a sentence.
_MAX_REPEATS = 3


def _norm(text: str) -> str:
    """Lower case, no punctuation except ' and -, no combining marks (Arabic short
    vowels, decomposed accents), single spaces."""
    folded = unicodedata.normalize("NFD", text.replace("\u2019", "'").lower())
    kept = "".join(
        " " if unicodedata.category(ch)[0] == "P" and ch not in "'-" else ch
        for ch in folded
        if unicodedata.category(ch)[0] != "Mn"
    )
    return " ".join(kept.split()).strip(" '-")


# The set, normalised once: what is_stop compares against.
_STOP_WORDS = {_norm(word) for word in _STOP_WORDS}


def heard_speech(pcm: bytes, rate: int) -> bool:
    """Whether any 30 ms window of the recording is louder than silence."""
    step = max(2, int(rate * WINDOW_S) * 2)
    return any(rms_dbfs(pcm[start : start + step]) > SILENCE_DBFS for start in range(0, len(pcm), step))


def clean_transcript(text: str) -> str:
    """The spoken words only; "" when the transcript holds nothing but noise tags."""
    words = _NOISE_TAGS.sub(" ", text or "")
    if not any(unicodedata.category(ch)[0] in "LN" for ch in words):
        return ""
    return " ".join(words.split())


def _negated(said: str) -> bool:
    """Whether a negation scopes the utterance: a whole negative word, or an ending.

    "मत रुको" and "ఆపకండి" are the same request - do not stop - and neither is a stop.
    An exact stop that carries a negative word of its own is still a stop ("never
    mind" is one), which is why the exact match is checked before this.
    """
    parts = said.split()
    if any(part in _NEGATIONS for part in parts):
        return True
    return any(part.endswith(_NEGATED_ENDINGS) for part in parts)


def is_stop(text: str) -> bool:
    """True when the whole utterance is a stop word, in any language we ship."""
    said = _norm(clean_transcript(text))
    said = _TRAIL.sub("", _LEAD.sub("", said)).strip()
    if said in _STOP_WORDS:
        return True
    # A stop that is negated is a request for the opposite, whatever stem it carries.
    if _negated(said):
        return False
    # "stop, stop" / "arrete arrete": the same stop word, said more than once.
    parts = said.split()
    return len(parts) in (2, _MAX_REPEATS) and len(set(parts)) == 1 and parts[0] in _STOP_WORDS
