"""The action journal, asked a question instead of read.

`drishti journal` prints what happened, in order. A person does not want the order:
he wants one fact out of it - where the file went, what he did on Tuesday, when he
last opened that app - and he asks for it in the language he thinks in, which is
Telugu, Tenglish or English.

So this is the journal's reader with a question in front of it. It reads the same
file `journal_view` reads, with the same chain check, and answers from the lines that
are in it. Three rules decide what an answer may say:

* an answer is built from the record and nothing else. No model is called and no
  screen is looked at, so the sentence cannot be a plausible guess at what he
  probably did;
* when the record does not hold the answer, it says that, and names what it could not
  tell apart. "Typing with no open beside it is not attributed to any file" is an
  answer, and a better one than a guess;
* a path it reports is checked against the disk as it is now, and a path that is gone
  is reported as gone. A path that does not exist is worse than no path.

Nothing here reaches the network, starts a process or sends an input. It imports the
reader and two word helpers and nothing else, which is what lets it answer on a
machine that is offline and what `tests/test_history.py` holds it to.

What it cannot answer matters as much. The journal keeps what a line said, so the
window a click landed in, the new name a document was saved under, and the file a
`type` went into are not in it. Each of those is named as a gap rather than filled in
from the nearest line.
"""

from __future__ import annotations

import difflib
import json
import re
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable, Iterable, Sequence

from drishti.journal_view import Replay, Step, read
from drishti.opening import language_of, norm

# What a question can be about. Anything else is not a question about the record, and
# `parse` says so with an empty kind rather than answering the nearest thing it knows.
KINDS = ("day", "where", "when", "files", "count", "last")

# The sentences that wrap an answer, in the four ways this user talks. The data lines
# under them are the record's own words and stay as they were written; only the
# connective sentences are translated, because a sentence of Telugu that a native
# speaker has to re-read is worse than a plain English one.
_SENTENCES: dict[str, dict[str, str]] = {
    "en": {
        "headline": "{day}: {n} actions, {sent} sent.",
        "headline_one": "{day}: 1 action, {sent} sent.",
        "nothing": "Nothing in the action journal for that.",
        "no_journal": "There is no action journal at {path}, so nothing has been recorded yet.",
        "only_planned": "Only planned lines here: a dry run recorded them, and nothing was sent.",
        "missing_path": "recorded, but it is not on disk now",
        "not_a_path": "a name the line recorded, not a path",
        "no_saves": (
            "The journal records files opened and text typed. It does not record saves, so a file it "
            "typed into is listed by the open beside it, and typing with no open beside it is not "
            "attributed to any file."
        ),
        "unknown": "That is not a question the action journal can answer.",
        "chain_broken": "The journal's chain is broken at line {line}, so the lines above it cannot be placed.",
        "read_as": "Read as: {parse}",
        "source": "The action journal, {chain}",
        "unreadable": "The journal has a line it cannot read at {line}, and it is not used here.",
    },
    "tenglish": {
        "headline": "{day}: {n} panulu, {sent} sent.",
        "headline_one": "{day}: 1 pani, {sent} sent.",
        "nothing": "Aa prashnaki journal lo emi ledu.",
        "no_journal": "{path} lo journal ledu, so inka emi record avvaledu.",
        "only_planned": "Ikkada plan lines matrame unnayi: dry run, emi pamppaledu.",
        "missing_path": "record lo undi, kani ippudu disk lo ledu",
        "not_a_path": "line lo unna peru, path kadu",
        "no_saves": (
            "Journal open chesina files, type chesina text record chestundi. Save ni record cheyyadu, "
            "so type chesina file pakkana unna open line tho kanipistundi, open leni typing e file ki "
            "ayyindo telidu."
        ),
        "unknown": "Adi action journal answer cheyagala prashna kadu.",
        "chain_broken": "Journal chain line {line} daggara tegindi, daani meeda unna lines ni cheppalenu.",
        "read_as": "Ila artham chesukunna: {parse}",
        "source": "Action journal, {chain}",
        "unreadable": "Journal lo {line} line chadavalenu, adi ikkada vadaledu.",
    },
    "te": {
        "headline": "{day}: {n} పనులు, {sent} పంపినవి.",
        "headline_one": "{day}: 1 పని, {sent} పంపినవి.",
        "nothing": "ఆ ప్రశ్నకు జర్నల్‌లో ఏమీ లేదు.",
        "no_journal": "{path} లో జర్నల్ లేదు, ఇంకా ఏమీ రికార్డ్ కాలేదు.",
        "only_planned": "ఇక్కడ ప్రణాళిక లైన్లే ఉన్నాయి: dry run, ఏమీ పంపలేదు.",
        "missing_path": "రికార్డులో ఉంది, కానీ ఇప్పుడు డిస్క్‌లో లేదు",
        "not_a_path": "లైన్‌లో ఉన్న పేరు, పాత్ కాదు",
        "no_saves": (
            "జర్నల్ తెరిచిన ఫైళ్లను, టైప్ చేసిన టెక్స్ట్‌ను రికార్డ్ చేస్తుంది. సేవ్‌ను రికార్డ్ చేయదు, "
            "కాబట్టి టైప్ చేసిన ఫైల్ పక్కన ఉన్న open లైన్‌తో కనిపిస్తుంది, open లేని టైపింగ్ ఏ ఫైల్‌కు "
            "అయిందో తెలియదు."
        ),
        "unknown": "అది యాక్షన్ జర్నల్‌కు సమాధానం చెప్పగల ప్రశ్న కాదు.",
        "chain_broken": "జర్నల్ గొలుసు {line} లైన్ దగ్గర తెగింది, దాని మీద లైన్లను చెప్పలేను.",
        "read_as": "ఇలా అర్థం చేసుకున్నాను: {parse}",
        "source": "యాక్షన్ జర్నల్, {chain}",
        "unreadable": "జర్నల్‌లో {line} లైన్ చదవలేను, అది ఇక్కడ వాడలేదు.",
    },
    "hi": {
        "headline": "{day}: {n} काम, {sent} भेजे।",
        "headline_one": "{day}: 1 काम, {sent} भेजे।",
        "nothing": "उस सवाल के लिए जर्नल में कुछ नहीं है।",
        "no_journal": "{path} पर जर्नल नहीं है, अभी कुछ रिकॉर्ड नहीं हुआ।",
        "only_planned": "यहाँ सिर्फ़ योजना की पंक्तियाँ हैं: ड्राई रन, कुछ नहीं भेजा।",
        "missing_path": "रिकॉर्ड में है, पर अब डिस्क पर नहीं",
        "not_a_path": "पंक्ति में लिखा नाम, पाथ नहीं",
        "no_saves": (
            "जर्नल खोली गई फ़ाइलें और टाइप किया टेक्स्ट रिकॉर्ड करता है। सेव रिकॉर्ड नहीं करता, "
            "इसलिए जिस फ़ाइल में टाइप हुआ वह पास की open पंक्ति से दिखती है, और बिना open वाला "
            "टाइपिंग किस फ़ाइल में गया, वह रिकॉर्ड में नहीं है।"
        ),
        "unknown": "यह सवाल जर्नल का जवाब नहीं है।",
        "chain_broken": "जर्नल की श्रृंखला पंक्ति {line} पर टूटी है, उसके ऊपर की पंक्तियाँ पक्की नहीं हैं।",
        "read_as": "मैंने इसे ऐसे समझा: {parse}",
        "source": "एक्शन जर्नल, {chain}",
        "unreadable": "जर्नल में पंक्ति {line} पढ़ी नहीं जा सकती, वह यहाँ नहीं वापरी गई।",
    },
}


def _sentence(language: str, key: str) -> str:
    """One connective sentence, in the language the question was asked in."""
    return _SENTENCES.get(language, _SENTENCES["en"])[key]


@dataclass(frozen=True)
class Question:
    """A question, read: what it asks, what it names, and the window it asks about."""

    raw: str
    kind: str
    language: str
    subject: str = ""
    since: float | None = None
    until: float | None = None
    window: str = ""
    understood: str = ""

    @property
    def asks(self) -> bool:
        """Whether this is a question the record can answer at all."""
        return bool(self.kind)


@dataclass(frozen=True)
class Finding:
    """One recorded line the answer is built from, with what it named and its state."""

    at: float
    line: str
    detail: str
    sent: bool
    verified: bool
    path: str = ""
    state: str = ""


@dataclass(frozen=True)
class Answer:
    """What the record says about a question, and whether it says anything at all."""

    question: Question
    headline: str
    lines: tuple[str, ...] = ()
    findings: tuple[Finding, ...] = ()
    known: bool = False
    journal: Path = Path("journal.jsonl")
    missing: bool = False
    chain: str = ""

    @property
    def spoken(self) -> str:
        """The answer as one sentence, for a caller that has a line to fill."""
        return " ".join(part for part in (self.headline, *self.lines[:1]) if part)


# ------------------------------------------------------------------- the words
# A question is read, not guessed at. These are the words that say which question it
# is, in the three ways this user talks. A Latin word is matched whole, so "put" does
# not match "computer"; a Telugu or Hindi word is matched as a stem, because the verb
# ending is attached to it ("చేశాను", "చేశావ్" and "చేసాను" are one word to this).

_WHERE = ("where", "ekkada", "ekada", "ఎక్కడ")
_PUT = (
    "put",
    "kept",
    "keep",
    "save",
    "saved",
    "saves",
    "pettanu",
    "pettin",
    "pettina",
    "pettindi",
    "దాచ",
    "పెట్ట",
)
_WHEN = ("when", "eppudu", "eppud", "ఎప్పుడు")
_FILES = ("files", "file", "ఫైల్స్", "ఫైల్")
_COUNT = ("how many", "enni", "ఎన్ని")
_LAST = ("last thing", "last action", "chivari", "చివరి", "just did", "just do")
_DAY_ASK = (
    "what did i",
    "what did you",
    "what have you",
    "what happened",
    "em chesanu",
    "em chesav",
    "em chesav",
    "em jarigindi",
    "ఏం చేశ",
    "ఏం చేస",
    "ఏం జరిగింది",
    "చేసిన పనులు",
    "summary",
    "summarise",
    "summarize",
)
# The words that make "files" a question about the record rather than an instruction:
# "open that file" is a task, and it must not be answered with a day's history.
_QUESTION_WORDS = ("which", "what", "em", "ఏ", "ఏం", "did", "how")

# What is left of a question once the question itself is taken out: pronouns, the
# verbs of asking, and the nouns that name the record rather than a thing in it.
_STOP = frozenset(
    """a an the that this those these it its is was were be been am are do does did done
    have has had you your yours i me my mine we our us they them their he she his her
    to of in on at for from by with about into over under again ever any all some
    and or but if then than so as up down out off just now
    last time times record journal history log logs action actions step steps
    app apps application file files folder open opened opening change changed changes
    touch touched edit edited save saved saved put kept use used using run ran start
    started show tell say said happen happened doing
    which what why who whose how many idi adi ee aa ila ala ikkada akkada roju ఇది అది ఈ ఆ ఇలా అలా ఇక్కడ అక్కడ రోజు
    ఏం ఏమి pani panulu chesanu chesav chesa chesina chesi chey cheyyi cheyyi cheyyu em enti enni చేశాను చేశావ్ చేశావు చేసాను చేసావ్ చేశ చేస
    ekkada ekada eppudu eppud pettanu pettin pettina chivari unnayi ayyindi jarigindi gata
    ninna monna eeroju iroju nenu nuvvu meeru manam lo na ki ni ku""".split()
)
_TENGLISH = frozenset(
    """ninna monna eeroju iroju ekkada ekada eppudu pettanu pettin chesanu chesav chesa
    chesina em enti enni panulu pani chivari unnayi ayyindi jarigindi gata nenu nuvvu""".split()
)
# The month names a date can be said with, longest first so "january" is not read as
# "jan" and then "uary".
_MONTHS = {
    "january": 1,
    "february": 2,
    "march": 3,
    "april": 4,
    "may": 5,
    "june": 6,
    "july": 7,
    "august": 8,
    "september": 9,
    "october": 10,
    "november": 11,
    "december": 12,
}
_MONTH_KEYS = "|".join(sorted(_MONTHS, key=len, reverse=True))
_DAY_WORDS: dict[str, int] = {
    "today": 0,
    "eeroju": 0,
    "iroju": 0,
    "ee roju": 0,
    "ఈరోజు": 0,
    "ఈ రోజు": 0,
    "आज": 0,
    "yesterday": 1,
    "ninna": 1,
    "నిన్న": 1,
    "day before yesterday": 2,
    "monna": 2,
    "మొన్న": 2,
}
_WEEKDAYS: dict[str, int] = {
    "monday": 0,
    "somavaram": 0,
    "సోమవారం": 0,
    "tuesday": 1,
    "mangalavaram": 1,
    "మంగళవారం": 1,
    "wednesday": 2,
    "budhavaram": 2,
    "బుధవారం": 2,
    "thursday": 3,
    "guruvaram": 3,
    "గురువారం": 3,
    "friday": 4,
    "shukravaram": 4,
    "శుక్రవారం": 4,
    "saturday": 5,
    "shanivaram": 5,
    "శనివారం": 5,
    "sunday": 6,
    "aadivaram": 6,
    "ఆదివారం": 6,
}
_LATIN = re.compile(r"^[\x00-\x7f]+$")


def _says(flat: str, *phrases: str) -> bool:
    """Whether one of these words is in the question, matched the way it is written.

    A Latin phrase is matched whole, so "put" does not answer for "computer". A phrase
    with Telugu or Hindi letters is matched inside the word, because the ending of a
    verb is attached to its stem and there is no word boundary to find.
    """
    for phrase in phrases:
        said = phrase.strip().lower()
        if not said:
            continue
        if _LATIN.match(said):
            if re.search(r"(?<!\w)%s(?!\w)" % re.escape(said), flat):
                return True
        elif said in flat:
            return True
    return False


def _language(text: str) -> str:
    """Telugu, Hindi, Tenglish or English, for the sentences that wrap the answer."""
    said = language_of(text)
    if said in ("te", "hi", "tenglish"):
        return said
    if set(norm(text).split()) & _TENGLISH:
        return "tenglish"
    return "en"


def _drop(flat: str, phrase: str) -> str:
    """The question with one phrase taken out of it.

    A Latin phrase is cut out where it stands. A Telugu or Hindi phrase takes its whole
    word with it: the verb ending is attached to the stem, so cutting only the stem
    leaves a piece of the ending behind and the piece becomes a name.
    """
    said = phrase.strip().lower()
    if not said:
        return flat
    if _LATIN.match(said):
        return re.sub(r"(?<!\w)%s(?!\w)" % re.escape(said), " ", flat)
    return " ".join(word for word in flat.split() if said not in word)


def _subject(flat: str) -> str:
    """What the question names: the file, the app, the thing, or "" when it names none.

    Everything that is the question rather than the thing asked about is taken out -
    the asking verbs, the day, the pronouns, the word for the record itself - and what
    is left is the name. A name that survives is compared with what the lines recorded,
    and nothing is invented when it does not.
    """
    working = flat
    for phrase in sorted(
        {*_WHERE, *_PUT, *_WHEN, *_FILES, *_COUNT, *_LAST, *_DAY_ASK, *_DAY_WORDS, *_WEEKDAYS, *_MONTHS},
        key=len,
        reverse=True,
    ):
        working = _drop(working, phrase)
    words = [
        word
        for word in working.split()
        if word not in _STOP and not word.isdigit() and word not in _MONTHS and word not in _WEEKDAYS
    ]
    return " ".join(words)


_ISO = re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b")
_DAY_MONTH = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(%s)\b(?:\s+(\d{4}))?" % _MONTH_KEYS)
_MONTH_DAY = re.compile(r"\b(%s)\s+(\d{1,2})(?:st|nd|rd|th)?\b(?:\s+(\d{4}))?" % _MONTH_KEYS)
WHOLE = "the whole record"


def _midnight(day: date) -> float:
    return datetime(day.year, day.month, day.day).timestamp()


def _a_day(day: date, label: str = "") -> tuple[float, float, str]:
    """One day, as a window of local time, and that day in words."""
    since = _midnight(day)
    return since, since + 86400 - 0.001, label or day.strftime("%d %b %Y")


def _close(word: str, candidates: Iterable[str]) -> str:
    """The candidate this word is a misspelling of, or "" when none is close enough.

    A day word is short and a transcript writes it by ear, so "ninnna" has to mean
    yesterday. The floor is high on purpose: "monna" and "ninna" are 0.8 alike and mean
    two different days, so a day word has to be a better match than that to be used.
    """
    if not _LATIN.match(word):
        return ""
    best, score = "", 0.0
    for candidate in candidates:
        if len(candidate) < 4 or len(word) < 4:
            continue
        ratio = difflib.SequenceMatcher(None, word, candidate).ratio()
        if ratio > score:
            best, score = candidate, ratio
    return best if score >= 0.85 else ""


def _window(raw: str, flat: str, today: date) -> tuple[float | None, float | None, str]:
    """The day the question names, as a window, or the whole record when it names none."""
    found = _ISO.search(raw)
    if found:
        try:
            return _a_day(date(int(found.group(1)), int(found.group(2)), int(found.group(3))))
        except ValueError:
            return None, None, WHOLE
    for pattern, first in ((_DAY_MONTH, "day"), (_MONTH_DAY, "month")):
        found = pattern.search(raw.lower())
        if not found:
            continue
        try:
            if first == "day":
                day_number, month_name = int(found.group(1)), found.group(2)
                year = int(found.group(3)) if found.group(3) else today.year
            else:
                month_name, day_number = found.group(1), int(found.group(2))
                year = int(found.group(3)) if found.group(3) else today.year
            return _a_day(date(year, _MONTHS[month_name], day_number))
        except (KeyError, ValueError):
            return None, None, WHOLE
    said = ""
    for word in sorted(_DAY_WORDS, key=len, reverse=True):
        if _says(flat, word):
            said = word
            break
    if not said:
        said = next((token for token in flat.split() if _close(token, _DAY_WORDS)), "")
    if said:
        back = _DAY_WORDS[_close(said, _DAY_WORDS) or said]
        day = today - timedelta(days=back)
        spoken = "the day before yesterday" if back == 2 else said
        return _a_day(day, f"{spoken}, {day.strftime('%d %b %Y')}")
    weekday = ""
    for candidate in sorted(_WEEKDAYS, key=len, reverse=True):
        if _says(flat, candidate):
            weekday = candidate
            break
    if not weekday:
        weekday = next((token for token in flat.split() if _close(token, _WEEKDAYS)), "")
    if weekday:
        index = _WEEKDAYS[_close(weekday, _WEEKDAYS) or weekday]
        back = (today.weekday() - index) % 7
        # "last Tuesday" on a Tuesday means the one before it; "on Tuesday" means today.
        if back == 0 and _says(flat, "last", "gata"):
            back = 7
        day = today - timedelta(days=back)
        return _a_day(day, f"{weekday.capitalize()}, {day.strftime('%d %b %Y')}")
    return None, None, WHOLE


_LABEL = {
    "day": "what I did",
    "where": "where a file went",
    "when": "when something was last opened",
    "files": "which files were opened",
    "count": "how many actions",
    "last": "the last action",
}


def parse(text: str, *, now: float | None = None) -> Question:
    """Read a question: which of the six it is, what it names, and the day it means.

    A question this cannot place comes back with an empty kind. That is the honest
    answer: the alternative is answering the nearest question it does know, which
    sounds right and is about something else.
    """
    raw = (text or "").strip()
    moment = time.time() if now is None else now
    today = date.fromtimestamp(moment)
    flat = norm(raw)
    since, until, window = _window(raw, flat, today)
    named = window != WHOLE
    language = _language(raw)
    subject = _subject(flat)
    asked = _says(flat, *_QUESTION_WORDS)
    if _says(flat, *_WHERE) and _says(flat, *_PUT):
        # "where did I put that file" names the file as "that", which is not a name. The
        # answer says so and gives the last file the record opened rather than nothing.
        kind = "where"
    elif _says(flat, *_WHEN) and subject:
        kind = "when"
    elif _says(flat, *_FILES) and asked:
        kind = "files"
    elif _says(flat, *_COUNT) and (named or _says(flat, "actions", "action", "panulu", "పనులు", "steps")):
        kind = "count"
    elif _says(flat, *_LAST):
        kind = "last"
    elif _says(flat, *_DAY_ASK) or named:
        kind = "day"
    else:
        kind = ""
    understood = " · ".join(
        part
        for part in (_LABEL.get(kind, "not a question about the record"), window, f'"{subject}"' if subject else "")
        if part
    )
    return Question(
        raw=raw,
        kind=kind,
        language=language,
        subject=subject,
        since=since,
        until=until,
        window=window,
        understood=understood,
    )


def asks(text: str, *, now: float | None = None) -> bool:
    """Whether this is a question the action journal can answer, without answering it."""
    return parse(text, now=now).asks


# ---------------------------------------------------------------- what a line says
_OPEN_LINE = re.compile(r"^open\s+(.+)$", re.IGNORECASE | re.DOTALL)
_QUOTES = "\"'"


def open_target(line: str) -> str:
    """The thing an `open` line named, or "" for any other line.

    The journal keeps the line as the model wrote it, so the name is the rest of the
    line with its quotes taken off. Nothing else is read out of it: an `open` names one
    thing, and a line that is not an open names nothing here.
    """
    found = _OPEN_LINE.match(line.strip())
    if not found:
        return ""
    text = found.group(1).strip()
    if len(text) >= 2 and text[0] in _QUOTES and text[-1] == text[0]:
        return text[1:-1].strip()
    return text


def looks_like_path(text: str) -> bool:
    """Whether a name is a place on disk rather than an app, a site or a setting.

    A drive letter, a separator or an extension is what a path has and a name does not.
    A URI is not a path even though it has separators, because there is no file at the
    other end of it to check.
    """
    said = text.strip()
    if not said or said.startswith(("http://", "https://", "ms-settings:", "mailto:", "www.")):
        return False
    if re.match(r"^[A-Za-z]:[\\/]", said):
        return True
    if "\\" in said or "/" in said:
        return True
    return bool(re.search(r"\.[A-Za-z0-9]{1,5}$", said))


def _on_disk(path: str) -> bool:
    return Path(path).exists()


def _matches(subject: str, target: str) -> bool:
    """Whether a recorded name is the thing the question named.

    Whole phrase first, then each word of it, then a word one letter or two away from a
    word in the target - which is how "crome" finds "chrome" without matching "teams"
    to "times". A subject of three letters or fewer has to appear as it was said: short
    words are the ones that match everything.
    """
    wanted = norm(subject)
    if not wanted:
        return True
    have = norm(target)
    if not have:
        return False
    if wanted in have:
        return True
    parts = have.split()
    for word in wanted.split():
        if len(word) < 3:
            continue
        if word in have:
            return True
        for part in parts:
            if len(part) >= 4 and difflib.SequenceMatcher(None, word, part).ratio() >= 0.85:
                return True
    return False


def _verb(line: str) -> str:
    """The verb a line starts with, which is what the record calls the action."""
    said = line.strip().split(" ", 1)[0].lower()
    return said or "?"


def _planned(step: Step) -> bool:
    """Whether the line was planned and never sent, which is what a dry run writes."""
    try:
        entry = json.loads(step.raw) if step.raw else {}
    except ValueError:
        return False
    return isinstance(entry, dict) and entry.get("planned") is True


def _clock(at: float) -> str:
    try:
        return datetime.fromtimestamp(at).strftime("%H:%M")
    except (OverflowError, OSError, ValueError):
        return "--:--"


def _day(at: float) -> str:
    try:
        return datetime.fromtimestamp(at).strftime("%d %b %Y")
    except (OverflowError, OSError, ValueError):
        return "an unknown day"


def _finding(step: Step, path: str, on_disk: Callable[[str], bool], words: dict[str, str]) -> Finding:
    """One line as evidence, with what the name is and whether it is still there."""
    if not looks_like_path(path):
        return Finding(step.at, step.line, step.detail, step.sent, step.verified, path, words["not_a_path"])
    state = "exists" if on_disk(path) else words["missing_path"]
    return Finding(step.at, step.line, step.detail, step.sent, step.verified, path, state)


def _verbs(steps: Sequence[Step]) -> list[tuple[str, int]]:
    counts: dict[str, int] = {}
    for step in steps:
        name = _verb(step.line)
        counts[name] = counts.get(name, 0) + 1
    return sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))


def _window_steps(replay: Replay, asked: Question) -> list[Step]:
    """The lines the question asks about: the window it named, or the whole record."""
    return [
        step
        for step in replay.steps
        if (asked.since is None or step.at >= asked.since) and (asked.until is None or step.at <= asked.until)
    ]


_Said = tuple[str, list[str], list[Finding], bool]


def _opened(steps: Iterable[Step], on_disk: Callable[[str], bool], words: dict[str, str]) -> dict[str, Finding]:
    """Every file the lines opened, by path, with the last line that opened it."""
    found: dict[str, Finding] = {}
    for step in steps:
        if not step.sent:
            continue
        target = open_target(step.line)
        if not target or not looks_like_path(target):
            continue
        found[target] = _finding(step, target, on_disk, words)
    return found


def _day_answer(
    asked: Question, replay: Replay, steps: list[Step], on_disk: Callable[[str], bool], words: dict[str, str]
) -> _Said:
    """What happened in a day: the verbs, the opens, and what did not go through.

    A day with nothing in it is answered as a day with nothing in it, and the record's
    last day with actions is named beside it, because "what did I do" the morning after
    a session means that session and not this empty morning.
    """
    if not steps and asked.since is not None:
        asked_day = datetime.fromtimestamp(asked.since).strftime("%d %b %Y")
        lines = [f"nothing recorded on {asked_day}"]
        if replay.steps:
            # The day asked about is empty, and the day that is not is the useful fact:
            # "what did I do yesterday" the morning after a session means that session.
            nearest = min(replay.steps, key=lambda step: abs(step.at - (asked.since or 0.0)))
            same_day = [step for step in replay.steps if _day(step.at) == _day(nearest.at)]
            lines.append(f"the nearest day with actions in the record is {_day(nearest.at)} ({len(same_day)} actions)")
        return words["nothing"], lines, [], True
    sent = [step for step in steps if step.sent]
    planned = [step for step in steps if _planned(step)]
    refused = [step for step in steps if not step.sent and not _planned(step)]
    template = words["headline_one"] if len(steps) == 1 else words["headline"]
    lines = [f"  {verb:<10} {count}" for verb, count in _verbs(sent)[:8]]
    if planned:
        lines.append(words["only_planned"] if not sent else f"{len(planned)} planned line(s) were not sent")
    if refused:
        lines.append(f"not sent ({len(refused)}):")
        lines.extend(f"  {_clock(step.at)} {step.line} - {step.detail}" for step in refused[:3])
    opened = _opened(steps, on_disk, words)
    if opened:
        lines.append("opened:")
        lines.extend(f"  {path} ({finding.state})" for path, finding in list(opened.items())[:8])
    if steps:
        lines.append(f"first {_clock(steps[0].at)}, last {_clock(steps[-1].at)} on {_day(steps[-1].at)}")
    findings = tuple(_finding(step, open_target(step.line), on_disk, words) for step in steps if step.sent)
    return template.format(day=asked.window, n=len(steps), sent=len(sent)), lines, list(findings), True


def _where_answer(
    asked: Question, replay: Replay, steps: list[Step], on_disk: Callable[[str], bool], words: dict[str, str]
) -> _Said:
    """Where a file went, from the opens that named it and nothing else.

    A file can be named by a `type` line as well, and that is said as a mention rather
    than an answer: typing a file's name does not put the file anywhere.
    """
    named = bool(asked.subject)
    if not named:
        # Nothing was named, so the question is "where did that go": the last file the
        # record opened is the only honest reading, and the sentence says it is that.
        last_file = [
            step for step in steps if step.sent and open_target(step.line) and looks_like_path(open_target(step.line))
        ]
        if not last_file:
            return (
                words["nothing"],
                [f"looked in {asked.window}: {len(steps)} lines, and no file was opened"],
                [],
                False,
            )
        last = last_file[-1]
        finding = _finding(last, open_target(last.line), on_disk, words)
        headline = (
            f"no file was named, so this is the last file the record opened: {_day(last.at)} at {_clock(last.at)}"
        )
        return headline, [f"  {finding.path} ({finding.state})"], [finding], True
    opened = [
        step
        for step in steps
        if step.sent and open_target(step.line) and _matches(asked.subject, open_target(step.line))
    ]
    if not opened:
        mentions = [step for step in steps if _matches(asked.subject, step.line)]
        lines = [f'looked in {asked.window}: {len(steps)} lines, none of them an open of "{asked.subject}"']
        if mentions:
            lines.append(f"{len(mentions)} line(s) mention it:")
            lines.extend(f"  {_clock(step.at)} {step.line}" for step in mentions[:3])
            lines.append("so the record does not say where it went")
        return words["nothing"], lines, [], False
    last = opened[-1]
    finding = _finding(last, open_target(last.line), on_disk, words)
    headline = f"{asked.subject}: the last open is {_day(last.at)} at {_clock(last.at)}"
    lines = [f"  {finding.path} ({finding.state})"]
    if len(opened) > 1:
        lines.append(f"  the same name appears in {len(opened) - 1} earlier open line(s)")
    return headline, lines, [finding], True


def _when_answer(
    asked: Question, replay: Replay, steps: list[Step], on_disk: Callable[[str], bool], words: dict[str, str]
) -> _Said:
    """When something was last opened, from the opens that named it.

    Only an open counts. An app the person started himself, or one a click on the
    taskbar started, is not an open line, and the answer says so rather than taking the
    nearest line that mentions the name.
    """
    opened = [
        step
        for step in steps
        if step.sent and open_target(step.line) and _matches(asked.subject, open_target(step.line))
    ]
    if not opened:
        lines = [
            f'looked in {asked.window}: {len(steps)} lines, none of them an open of "{asked.subject}"',
            "the journal knows what Drishti opened itself; an app opened by hand is not in it",
        ]
        return words["nothing"], lines, [], False
    last = opened[-1]
    finding = _finding(last, open_target(last.line), on_disk, words)
    headline = f"{asked.subject}: last opened {_day(last.at)} at {_clock(last.at)}"
    lines = [f"  {finding.path} ({finding.state})"]
    if len(opened) > 1:
        lines.append(f"  {len(opened)} opens of it in the record")
    return headline, lines, [finding], True


def _files_answer(
    asked: Question, replay: Replay, steps: list[Step], on_disk: Callable[[str], bool], words: dict[str, str]
) -> _Said:
    """Which files were opened, and the one thing the record cannot say about them.

    A file changed by typing into it is listed by the open beside it. A save is not a
    line the journal writes, so a file that was changed and saved is listed as opened,
    and typing with no open beside it is not attributed to a file at all.
    """
    opened = _opened(steps, on_disk, words)
    typed = [step for step in steps if step.sent and _verb(step.line) in ("type", "el_type")]
    if not opened:
        lines = [f"looked in {asked.window}: {len(steps)} lines, and none of them opened a file"]
        if typed:
            lines.append(f"{len(typed)} typing line(s), with no open beside them")
        lines.append(words["no_saves"])
        return words["nothing"], lines, [], False
    headline = f"{asked.window}: {len(opened)} file(s) opened"
    lines = [f"  {path} ({finding.state})" for path, finding in list(opened.items())[:12]]
    if typed:
        lines.append(f"{len(typed)} typing line(s) in the same window")
    lines.append(words["no_saves"])
    return headline, lines, list(opened.values()), True


def _count_answer(
    asked: Question, replay: Replay, steps: list[Step], on_disk: Callable[[str], bool], words: dict[str, str]
) -> _Said:
    """How many actions, and of which verbs.

    Zero is an answer: a day with no lines is a day the record says nothing happened on,
    which is different from a question the record cannot answer.
    """
    sent = [step for step in steps if step.sent]
    template = words["headline_one"] if len(steps) == 1 else words["headline"]
    headline = template.format(day=asked.window, n=len(steps), sent=len(sent))
    lines = [f"  {verb:<10} {count}" for verb, count in _verbs(sent)[:8]]
    return headline, lines, [], True


def _last_answer(
    asked: Question, replay: Replay, steps: list[Step], on_disk: Callable[[str], bool], words: dict[str, str]
) -> _Said:
    """The last action that reached the client, with what it was and whether it worked."""
    sent = [step for step in replay.steps if step.sent]
    if not sent:
        planned = [step for step in replay.steps if _planned(step)]
        lines = [f"the record has {len(replay.steps)} line(s) and none of them was sent"]
        if planned:
            lines.append(words["only_planned"])
        return words["nothing"], lines, [], False
    last = sent[-1]
    headline = f"the last action sent was {_day(last.at)} at {_clock(last.at)}"
    lines = [
        f"  {last.line}",
        f"  {'sent' if last.sent else 'not sent'}, {'verified' if last.verified else 'not verified'}: {last.detail}",
    ]
    return headline, lines, [_finding(last, open_target(last.line), on_disk, words)], True


_BUILDERS: dict[str, Callable[[Question, Replay, list[Step], Callable[[str], bool], dict[str, str]], _Said]] = {
    "day": _day_answer,
    "where": _where_answer,
    "when": _when_answer,
    "files": _files_answer,
    "count": _count_answer,
    "last": _last_answer,
}

_HELP = (
    'It can answer "where did I put the invoice", "what did I do yesterday", '
    '"when did I last open chrome", "which files did I open on Tuesday", '
    '"how many actions yesterday" and "what was the last thing you did".'
)


def answer(
    text: str, journal: Path, *, now: float | None = None, exists: Callable[[str], bool] | None = None
) -> Answer:
    """Answer one question from one journal. Reads only, and says when it cannot."""
    asked = parse(text, now=now)
    path = Path(journal)
    replay = read(path)
    words = _SENTENCES.get(asked.language, _SENTENCES["en"])
    on_disk = _on_disk if exists is None else exists
    if replay.missing:
        return Answer(asked, words["no_journal"].format(path=path), (), (), False, path, True, "no file")
    if not asked.kind:
        return Answer(asked, words["unknown"], (_HELP,), (), False, path, False, replay.chain)
    steps = _window_steps(replay, asked)
    headline, lines, findings, known = _BUILDERS[asked.kind](asked, replay, steps, on_disk, words)
    if replay.broken_at is not None:
        lines.append(words["chain_broken"].format(line=replay.broken_at))
    return Answer(asked, headline, tuple(lines), tuple(findings), known, path, False, replay.chain)


def render(answer: Answer) -> str:
    """The answer as a person reads it: the sentence, the evidence, then what was read."""
    parts = [answer.headline, *answer.lines]
    if answer.question.understood:
        parts.append(_sentence(answer.question.language, "read_as").format(parse=answer.question.understood))
    # What was read, not where it lives. The journal's path is the machine's
    # business: a person asking where a file went does not need to be told the
    # folder this product keeps its own record in, and printing it answers a
    # question nobody asked. The line count stays, because it is the half of
    # this sentence that says the answer is not empty.
    parts.append(_sentence(answer.question.language, "source").format(chain=answer.chain or "not read"))
    return "\n".join(parts)


def _iso(at: float | None) -> str:
    if at is None:
        return ""
    try:
        return datetime.fromtimestamp(at).isoformat(timespec="seconds")
    except (OverflowError, OSError, ValueError):
        return ""


def as_dict(answer: Answer) -> dict[str, object]:
    """The same answer as fields, for a caller that has to read it rather than print it."""
    asked = answer.question
    return {
        "question": {
            "raw": asked.raw,
            "kind": asked.kind,
            "language": asked.language,
            "subject": asked.subject,
            "since": _iso(asked.since),
            "until": _iso(asked.until),
            "window": asked.window,
            "understood": asked.understood,
        },
        "known": answer.known,
        "headline": answer.headline,
        "lines": list(answer.lines),
        "findings": [
            {
                "at": _iso(finding.at),
                "line": finding.line,
                "detail": finding.detail,
                "sent": finding.sent,
                "verified": finding.verified,
                "path": finding.path,
                "state": finding.state,
            }
            for finding in answer.findings
        ],
        "journal": str(answer.journal),
        "missing": answer.missing,
        "chain": answer.chain,
    }
