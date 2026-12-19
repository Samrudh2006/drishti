"""Instant commands: the small English grammar Drishti answers before any model call.

    open <app, folder or address>   -> open "<name>"
    scroll up|down [N]              -> scroll X Y 0 DY   (a notch is 3 lines; three by default)
    scroll down a page | page down  -> scroll X Y 0 DY   (a page is 85% of the frame height)
    next tab | previous tab         -> press control+tab | press control+shift+tab
    zoom in | zoom out              -> press cmd+= | press cmd+-   (ctrl on Windows and Linux)
    find | go back | go forward | reload | new tab | undo
                                    -> the browser's own shortcut, but only in a known browser
                                       (undo works everywhere: it means the same thing)
    press <chord>                   -> press <chord>
    click | double click | right click -> at the pointer
    click <number>                  -> press #<number>, the control the app numbers
    type <text>                     -> type "<text>"
    again | a little more           -> the scroll that just ran, if it was within fifteen seconds
    another page                    -> that same scroll again, else one page down

A match becomes ordinary command lines, which the session runs through the safety
gate and its mode exactly like lines a model wrote. Anything else returns None and
goes to the model as it always did - including phrases that only look like a command
("open the settings and turn on dark mode", "type a reply to Anna"). Nothing here
needs a model, a network or a key.

The grammar is deliberately narrow. A phrase that is not recognised costs one model
call; a phrase that is recognised wrongly types the wrong thing into whatever has
focus, which is why every family below is an exact full match and why anything with a
joining word in it ("and", "then", "to", "with") is left to the planner.

The phrases are the languages Drishti speaks: English, Telugu script, Hindi script,
and the romanized Telugu-English he actually talks in. Telugu and Hindi both put the verb
last and carry the command on it - "kindha scroll chey" is "scroll down", "chrome kholo"
is "open Chrome" - so `_spoken()` rewrites such a sentence into the English phrase the
families above already match, and the families decide the rest: a notch is still 120 px
and a page is still 85% of the frame however the sentence was said. There is no second
grammar with its own numbers. A sentence it cannot rewrite whole goes to the planner
exactly as an unknown English one does, a refusal ("scroll chey vaddu", "neeche scroll
mat karo") is never rewritten at all, and a phrase in any other language is not guessed
at - it falls through to the model, which can read it.

The languages whose word order this rewrite cannot carry - Simplified Chinese, Urdu,
Bangla, Brazilian Portuguese - get one list of whole phrases each in `instant_phrases`,
rewritten to the same English phrases. A phrase in one of them is a command; anything
else in those languages is still the planner's.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, replace
from typing import Any, Callable

from drishti.engine.keys import parse_combo
from drishti.instant_phrases import spoken_command
from drishti.intent import refusal_word
from drishti.platforms import resolve_platform
from drishti.engine.commands import MAX_ELEMENT_ID, MAX_TYPE_CHARS, quote
from drishti.engine.commands import MAX_OPEN_CHARS as MAX_LINK_CHARS
from drishti.open_links import instant_link, link_error

# How long "again" stays meaningful after a scroll.
REPEAT_WINDOW_S = 15.0
# A scroll notch: three 40 px lines, in screenshot space.
NOTCH_PX = 120
DEFAULT_NOTCHES = 3
MAX_NOTCHES = 30
# The longest app name the grammar will open; longer is a sentence, not a name.
MAX_OPEN_CHARS = 60
# A page keeps some of the previous screen visible, which is how a reader knows
# where they are.
PAGE_FRACTION = 0.85
MAX_PAGES = 10
# The smallest a half-scroll may become: one line, so "a little more" still moves.
MIN_SCROLL_PX = 40

# -- the words that make a phrase a task rather than a command -----------------
# A joining word or a piece of punctuation means more than one thing was asked for,
# and the planner is the thing that can hold two of them.
_TASKY = re.compile(
    r"\b(and|then|in|into|on|onto|to|with|for|from|at|about|after|before|until|so|that|which|if)\b|[,;:!?]", re.I
)
_ARTICLE = re.compile(r"^(a|an|the|my|some|this|that|new)\b", re.I)
_OPEN_NAME = re.compile(r"^[\w .'&+~/-]+$")
# "please", "hey Drishti", "can you" - said to a person, not part of the command.
_POLITE = re.compile(
    r"^(?:please\s+|hey\s+drishti[,\s]+|drishti[,\s]+|can you\s+|could you\s+|dayachesi\s+|దయచేసి\s+)+",
    re.I,
)
_PLEASE_SUFFIX = re.compile(r"\splease[.!]*$", re.I)

# -- the scroll family --------------------------------------------------------
_SCROLL = re.compile(
    r"^scroll\s+(up|down)(?:\s+(?:by\s+)?(\d{1,3})(?:\s+(?:times|notches|steps|lines))?|\s+(a\s+(?:little\s+)?bit|a\s+little|a\s+lot|more))?$",
    re.I,
)
_NUM = {"a": 1, "one": 1, "1": 1, "two": 2, "three": 3, "four": 4, "five": 5}
_PAGE_SCROLL = re.compile(
    r"^(?:scroll|go|move)\s+(up|down)\s+(?:by\s+)?"
    r"(?:(half)\s+(?:a\s+|of\s+a\s+)?|(a|one|two|three|four|five|\d{1,2})\s+(?:full\s+|whole\s+|entire\s+)?)"
    r"(?:page|screen)s?$",
    re.I,
)
_PAGE_KEY = re.compile(r"^page\s+(up|down)$", re.I)
_ANOTHER_PAGE = re.compile(r"^(?:another|one\s+more|next)\s+(?:full\s+)?(?:page|screen)$|^another(?:\s+one)?$", re.I)

# -- the rest of the grammar --------------------------------------------------
_TAB = re.compile(r"^(?:(?:go|switch)\s+to\s+)?(?:the\s+)?(next|previous|prev)\s+tab$", re.I)
_ZOOM = re.compile(r"^zoom\s+(in|out)$", re.I)
_CLICK = re.compile(r"^(?:(double|right)[\s-]?)?click(?:\s+(?:here|there|it|that))?$", re.I)
# "click 3" means the control the app numbered 3 in the list it sent, and nothing
# else: a bare "press 3" is left alone because on a keyboard it is the digit key, and
# a phrase with a joining word in it is a sentence the planner has to read.
_NUMBERED = (
    # English
    re.compile(
        r"^(?:click|choose|select|tap)\s+(?:on\s+)?(?:the\s+)?(?:number|no\.?|item|element|option)?\s*(\d{1,3})$", re.I
    ),
    re.compile(r"^(?:number|no\.?|item|element|option)\s*(\d{1,3})\s*(?:click|choose|select|tap)$", re.I),
    # Hindi (Devanagari)
    re.compile(r"^(?:क्लिक|चुनें|दबाएं|दबाएँ)\s*(\d{1,3})$"),
    re.compile(r"^(\d{1,3})\s*(?:पर|को)\s*(?:क्लिक\s*करें|क्लिक\s*करो|चुनें|दबाएं|दबाएँ)$"),
    re.compile(r"^(\d{1,3})\s*(?:क्लिक|चुनें|दबाएं)$"),
    # Telugu
    re.compile(r"^(?:క్లిక్|నొక్కండి|ఎంచుకోండి)\s*(\d{1,3})$"),
    re.compile(r"^(\d{1,3})\s*(?:పై|మీద)\s*(?:క్లిక్\s*చేయండి|క్లిక్\s*చెయ్|నొక్కండి|ఎంచుకోండి)$"),
    re.compile(r"^(\d{1,3})\s*(?:క్లిక్\s*చేయండి|క్లిక్\s*చెయ్|నొక్కండి|ఎంచుకోండి)$"),
    # Telugu-English as he says it
    re.compile(
        r"^(?:click|choose|select)\s*(?:number|no\.?|item)?\s*(\d{1,3})\s*(?:click|chey|cheyandi|cheyyandi|nokkandi|nokandi)?$",
        re.I,
    ),
    re.compile(r"^(\d{1,3})\s*(?:click\s*(?:chey|cheyandi|cheyyandi)|nokkandi|nokandi)$", re.I),
)
_REPEAT = re.compile(
    r"^(?:(again|once\s+more|one\s+more\s+time|keep\s+going|keep\s+scrolling|scroll\s+more|more)"
    r"|((?:a\s+)?(?:little|tiny|bit|wee)(?:\s+bit)?\s+more))$",
    re.I,
)

# -- the shortcuts, by exact phrasing only ------------------------------------
# Each is one key chord: nothing is typed and no text field is involved, so a phrase
# that is not exactly one of these goes to the model ("find Jev on this page",
# "go back to the inbox").
_SHORTCUT_PHRASES = {
    "find": (
        r"find|find\s+(?:on|in)\s+(?:this\s+|the\s+)?page|(?:open|show)\s+(?:the\s+)?find(?:\s+bar)?"
        r"|search\s+(?:on\s+)?(?:this|the)\s+page"
    ),
    "back": r"(?:go\s+)?back|go\s+back\s+a\s+page",
    "forward": r"go\s+forward",  # a bare "forward" could mean an email
    "reload": r"(?:reload|refresh)(?:\s+(?:the|this)\s+page)?",
    "new_tab": r"(?:open\s+)?(?:a\s+)?new\s+tab",
    "undo": r"undo(?:\s+(?:that|it|this))?",
}
_SHORTCUT = re.compile("^(?:" + "|".join(f"(?P<{name}>{rx})" for name, rx in _SHORTCUT_PHRASES.items()) + ")$", re.I)

# The same chord means something else outside a browser: cmd+r is Run in Xcode and
# Reply in Mail, cmd+[ outdents code, cmd+t opens the Fonts panel in Mail, cmd+f
# searches the source rather than the page. Those run only when the app input goes to
# is a known browser; anywhere else the phrase goes to the model. Undo is global.
BROWSER_ONLY = frozenset({"find", "back", "forward", "reload", "new_tab"})

# Browser names as the clients report them (macOS localizedName, the Windows and
# Linux target's name), lowercased and without ".exe".
_BROWSER_NAMES = frozenset(
    {
        "chrome",
        "msedge",
        "edge",
        "arc",
        "orion",
        "zen",
        "zen browser",
        "duckduckgo",
        "librewolf",
        "waterfox",
        "floorp",
        "vivaldi",
        "sigmaos",
        "dia",
        "comet",
        "thorium",
        "yandex",
        "whale",
        "naver whale",
        "epiphany",
        "gnome web",
        "konqueror",
        # Firefox-based browsers whose shortcuts are the same chords. The whole name is
        # the name: "tor" alone is the daemon and "mullvad" alone is the VPN app, and a
        # shortcut pressed into either of those is a keystroke into something that is not
        # a page. The clients report these two as their own app names.
        "tor browser",
        "mullvad browser",
    }
)
# Families with channels and editions: "Google Chrome Canary", "Firefox Developer
# Edition", "Safari Technology Preview", "Microsoft Edge Beta".
_BROWSER_FAMILY = re.compile(
    r"^(?:google\s+chrome|chromium|microsoft\s+edge|mozilla\s+firefox|firefox|safari|brave(?:\s+browser)?|opera)"
    r"(?:\s.*)?$"
)


class InstantError(ValueError):
    """A matched command that cannot run here; the message is for the user."""


@dataclass(frozen=True)
class Intent:
    kind: str  # open | scroll | press | click | element | type | repeat
    text: str = ""  # open: the name; type: the text
    keys: tuple[str, ...] = ()
    dx: int = 0
    dy: int = 0
    button: str = "left"
    count: int = 1
    scale: float = 1.0  # repeat: 1 = again, 0.5 = a little more
    pages: float = 0.0  # scroll: signed pages (down > 0); plan() turns it into pixels
    index: int = 0  # element: the control's number in the app's own list
    # What was said, and in which language, for the trace: a Telugu or Hindi sentence
    # reports the English phrase it was rewritten to, so a match can be read back rather
    # than assumed from the shape of the sentence.
    phrase: str = ""
    language: str = "en"  # en | tenglish | te | hi


# A family answers twice: did it recognise the phrase at all, and if so what it means.
# The difference matters - "open the settings and turn on dark mode" is recognised as
# an open and refused, and refusing must stop the search rather than fall through to
# the next family and match something shorter.
_NO: tuple[bool, "Intent | None"] = (False, None)
_REFUSED: tuple[bool, "Intent | None"] = (True, None)


def is_browser(app: str | None) -> bool:
    """True when `app` (a reported or target app name) is a known web browser."""
    if not isinstance(app, str):
        return False
    name = re.sub(r"\.exe$", "", app.strip().lower()).strip()
    # macOS reports a bundle name with its extension when the app is named by path, and
    # `app_refusal` reads both spellings; this is the same app either way.
    name = name.removesuffix(".app").strip()
    return name in _BROWSER_NAMES or bool(_BROWSER_FAMILY.match(name))


def _shortcut_keys(name: str, platform: str | None) -> tuple[str, ...]:
    mac = resolve_platform(platform) == "macos"
    if name == "back":
        return ("cmd", "[") if mac else ("alt", "left")
    if name == "forward":
        return ("cmd", "]") if mac else ("alt", "right")
    key = {"find": "f", "reload": "r", "new_tab": "t", "undo": "z"}[name]
    return ("cmd" if mac else "control", key)


def _quoted(s: str) -> str | None:
    s = s.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'“":
        return s[1:-1]
    if len(s) >= 2 and s[0] == "“" and s[-1] == "”":
        return s[1:-1]
    return None


# -- the families -------------------------------------------------------------


def _address(request: str) -> Intent | None:
    """An address said after "open", which opens as a link rather than a name.

    Done before the sentence punctuation comes off, because a trailing dot may belong
    to the address itself.
    """
    found = re.fullmatch(r"open\s+(.+)", request, re.I)
    if not found:
        return None
    rest = found[1]
    quoted = _quoted(rest)
    if quoted is not None or not any(c.isspace() for c in rest):
        link = instant_link(quoted or rest)
        if link:
            return Intent("open", text=link)
    return None


def _shortcut(low: str, phrase: str, app: str | None, platform: str | None) -> tuple[bool, Intent | None]:
    """A browser shortcut, by exact phrasing. A quoted word is text to act on, not a
    shortcut ("search 'undo'"), so those never reach here."""
    if any(q in phrase for q in "\"'“”‘«»"):
        return _NO
    found = _SHORTCUT.match(low.lstrip("¡¿").strip())
    if not (found and found.lastgroup):
        return _NO
    if found.lastgroup in BROWSER_ONLY and not is_browser(app):
        # Not here, and not as anything else either: "open the find bar" must not
        # become `open "find bar"`.
        return _REFUSED
    return True, Intent("press", keys=_shortcut_keys(found.lastgroup, platform))


def _typing(verb: str, rest: str) -> tuple[bool, Intent | None]:
    """`type ...`. Unquoted text is literal only when it does not read like a task:
    "type a reply to Anna" goes to the model, and quoting it types it."""
    if verb != "type" or not rest:
        return _NO
    quoted = _quoted(rest)
    body = quoted if quoted is not None else rest
    if quoted is None and (_ARTICLE.match(body) or _TASKY.search(body)):
        return _REFUSED
    if not body or len(body) > MAX_TYPE_CHARS or "\n" in body or not body.isprintable():
        return _REFUSED
    return True, Intent("type", text=body)


def _opening(verb: str, rest: str) -> tuple[bool, Intent | None]:
    """`open <app or folder>`, with the words a person wraps a name in removed."""
    if verb != "open" or not rest:
        return _NO
    name = re.sub(r"^(the|my)\s+", "", rest, flags=re.I).strip()
    name = re.sub(r"\s(app|application)$", "", name, flags=re.I).strip()
    name = re.sub(r"\sfolder$", "", name, flags=re.I).strip()
    too_vague = {"tab", "window", "it", "this", "that", "up", "a new tab", "new tab"}
    if (
        not name
        or len(name) > MAX_OPEN_CHARS
        or len(name.split()) > 4
        or not _OPEN_NAME.match(name)
        or _ARTICLE.match(name)
        or _TASKY.search(name)
        or name.lower() in too_vague
    ):
        return _REFUSED
    return True, Intent("open", text=name)


def _scroll(low: str) -> tuple[bool, Intent | None]:
    """`scroll up|down [N|a bit|a lot|more]`, in notches of `NOTCH_PX`."""
    found = _SCROLL.match(low)
    if not found:
        return _NO
    sign = 1 if found.group(1) == "down" else -1
    notches = DEFAULT_NOTCHES
    if found.group(2):
        notches = int(found.group(2))
        if not 1 <= notches <= MAX_NOTCHES:
            return _REFUSED
    elif found.group(3):
        word = found.group(3)
        notches = 8 if "lot" in word else DEFAULT_NOTCHES if word == "more" else 1
    return True, Intent("scroll", dy=sign * notches * NOTCH_PX)


def _page_scroll(low: str) -> tuple[bool, Intent | None]:
    """`scroll down half a page`, `scroll up 2 pages`."""
    found = _PAGE_SCROLL.match(low)
    if not found:
        return _NO
    sign = 1 if found.group(1) == "down" else -1
    if found.group(2):
        return True, Intent("scroll", pages=sign * 0.5)
    pages = _NUM.get(found.group(3)) or int(found.group(3))
    if not 1 <= pages <= MAX_PAGES:
        return _REFUSED
    return True, Intent("scroll", pages=float(sign * pages))


def _page_key(low: str) -> tuple[bool, Intent | None]:
    """`page down` / `page up`, which is one page in that direction."""
    found = _PAGE_KEY.match(low)
    if not found:
        return _NO
    return True, Intent("scroll", pages=1.0 if found.group(1) == "down" else -1.0)


def _recent_scroll(last_scroll: tuple[float, int, int] | None, now: float | None) -> tuple[int, int] | None:
    """The scroll that just ran, if it was recent enough and it moved."""
    if last_scroll is None or now is None:
        return None
    when, dx, dy = last_scroll
    if 0 <= now - when <= REPEAT_WINDOW_S and (dx or dy):
        return dx, dy
    return None


def _another_page(
    low: str, last_scroll: tuple[float, int, int] | None, now: float | None
) -> tuple[bool, Intent | None]:
    """`another page`: the same scroll again when one just ran, else one page down."""
    if not _ANOTHER_PAGE.match(low):
        return _NO
    recent = _recent_scroll(last_scroll, now)
    if recent is not None:
        return True, Intent("repeat", dx=recent[0], dy=recent[1])
    if low.startswith("another") and "page" not in low and "screen" not in low:
        return _REFUSED  # a bare "another" means nothing without a scroll just before
    return True, Intent("scroll", pages=1.0)


def _tab(low: str) -> tuple[bool, Intent | None]:
    found = _TAB.match(low)
    if not found:
        return _NO
    keys = ("control", "tab") if found.group(1) == "next" else ("control", "shift", "tab")
    return True, Intent("press", keys=keys)


def _zoom(low: str, platform: str | None) -> tuple[bool, Intent | None]:
    found = _ZOOM.match(low)
    if not found:
        return _NO
    shortcut = "cmd" if resolve_platform(platform) == "macos" else "control"  # ctrl on Windows and Linux
    return True, Intent("press", keys=(shortcut, "=") if found.group(1) == "in" else (shortcut, "-"))


def _pressing(verb: str, rest: str) -> tuple[bool, Intent | None]:
    """`press <chord>`: up to five keys, parsed by the same parser the model's lines
    go through, so a chord means one thing however it was said."""
    if verb != "press" or not rest:
        return _NO
    chord = re.sub(r"^(the\s+)", "", rest, flags=re.I)
    chord = re.sub(r"\s(key|keys)$", "", chord, flags=re.I).strip()
    words = chord.replace("+", " ").split()
    if not words or len(words) > 5:
        return _REFUSED
    combo = parse_combo("+".join(words))
    if combo is None:
        return _REFUSED
    return True, Intent("press", keys=tuple(combo))


def _click(low: str) -> tuple[bool, Intent | None]:
    found = _CLICK.match(low)
    if not found:
        return _NO
    modifier = found.group(1)
    if modifier == "double":
        return True, Intent("click", count=2)
    if modifier == "right":
        return True, Intent("click", button="right")
    return True, Intent("click")


def _numbered(phrase: str) -> tuple[bool, Intent | None]:
    """`click 3` and its three other phrasings: the control the app numbered 3.

    The number is checked against the same bound the command parser uses, so a
    phrase that could never name a control is refused here rather than turned into a
    line the parser rejects a turn later. Whether number 3 exists on screen is not
    known here - that needs the app's list, and `plan()` is where the list is read.
    """
    for pattern in _NUMBERED:
        found = pattern.match(phrase)
        if not found:
            continue
        number = int(found.group(1))
        if not 1 <= number <= MAX_ELEMENT_ID:
            return _REFUSED
        return True, Intent("element", index=number)
    return _NO


def _repeat(low: str, last_scroll: tuple[float, int, int] | None, now: float | None) -> tuple[bool, Intent | None]:
    """`again` and `a little more`: the same scroll, the second at half of it."""
    found = _REPEAT.match(low)
    if not found:
        return _NO
    recent = _recent_scroll(last_scroll, now)
    if recent is None:
        return _REFUSED
    return True, Intent("repeat", dx=recent[0], dy=recent[1], scale=0.5 if found.group(2) else 1.0)


def _phrase_intent(
    phrase: str,
    *,
    last_scroll: tuple[float, int, int] | None = None,
    now: float | None = None,
    platform: str | None = None,
    app: str | None = None,
) -> Intent | None:
    """The English grammar on one cleaned phrase: the address form, then the families."""
    if address := _address(phrase):
        return address
    low = phrase.lower()
    verb, _, rest = phrase.partition(" ")
    verb = verb.lower()
    rest = rest.strip()

    families: tuple[Callable[[], tuple[bool, Intent | None]], ...] = (
        lambda: _shortcut(low, phrase, app, platform),
        lambda: _typing(verb, rest),
        lambda: _opening(verb, rest),
        lambda: _scroll(low),
        lambda: _page_scroll(low),
        lambda: _page_key(low),
        lambda: _another_page(low, last_scroll, now),
        lambda: _tab(low),
        lambda: _zoom(low, platform),
        lambda: _pressing(verb, rest),
        lambda: _numbered(phrase),
        lambda: _click(low),
        lambda: _repeat(low, last_scroll, now),
    )
    for family in families:
        recognised, intent = family()
        if recognised:
            return intent
    return None


def match(
    text: str,
    *,
    last_scroll: tuple[float, int, int] | None = None,
    now: float | None = None,
    platform: str | None = None,
    app: str | None = None,
) -> Intent | None:
    """The instant command `text` asks for, or None (send it to the model).

    `last_scroll` is (time, dx, dy) of the last scroll that ran in this session;
    "again" and "a little more" match only within fifteen seconds of it.
    `platform` (session.create; None: the brain's own OS) decides the zoom chord.
    `app` is the app input goes to (the target app, else the frontmost app the client
    reports; None: unknown), which decides whether a browser shortcut may run.

    The intent says what was said and in which language, and for a Telugu sentence it
    says the English phrase it was rewritten to, so the match can be read back.
    """
    if not isinstance(text, str) or "\n" in text.strip() or len(text) > MAX_TYPE_CHARS + 16:
        return None
    request = _POLITE.sub("", text.strip())
    if please := _PLEASE_SUFFIX.search(request):
        request = request[: please.start()].rstrip().removesuffix(",")
    if address := _address(request):
        return replace(address, phrase=request)
    phrase = request.replace("’", "'").rstrip(" .!").strip()
    if not phrase:
        return None
    # The languages whose word order the rewrite below cannot carry (instant_phrases):
    # whole phrases only, each one rewritten to the English phrase the families answer,
    # so a distance or a key is still decided in one place. A sentence that is not one of
    # those phrases falls through untouched, exactly as it did before the tables existed.
    if (phrased := spoken_command(phrase)) is not None:
        canonical, language = phrased
        intent = _phrase_intent(canonical, last_scroll=last_scroll, now=now, platform=platform, app=app)
        if intent is None:
            return None  # known, and not something that may run here: the planner
        return replace(intent, phrase=canonical, language=language)
    # Telugu and Hindi first when the sentence is one of them: both put the verb last, so
    # the English families would read "chrome ni open chey" as an app called "chrome ni
    # open" and "chrome kholo" as nothing at all.
    if (spoken := _language_of(phrase.lower().split())) is not None:
        said = _spoken(phrase, spoken)
        if said is None:
            # One of his languages, and not a phrase this grammar rewrites. A numbered
            # control is not a phrase at all - "క్లిక్ 3", "click 3 chey" - and its table
            # already carries the Telugu and Hindi shapes, so it gets its look here.
            # Everything else is the planner's: the English families must not see these
            # words, because "type chey" would type the word "chey".
            recognised, numbered = _numbered(phrase)
            if not recognised or numbered is None:
                return None
            return replace(numbered, phrase=phrase, language=spoken.tag_for(phrase))
        canonical, language = said
        intent = _phrase_intent(canonical, last_scroll=last_scroll, now=now, platform=platform, app=app)
        if intent is None:
            return None  # known, and not something that may run here: the planner
        return replace(intent, phrase=canonical, language=language)
    intent = _phrase_intent(phrase, last_scroll=last_scroll, now=now, platform=platform, app=app)
    return replace(intent, phrase=phrase) if intent is not None else None


# -- the same commands, said in the languages he speaks ----------------------
# Telugu and Hindi, in their own scripts and in the Latin letters a recogniser hands back
# for them, and one rewrite step: tag every word, and let the tags spell a phrase the
# families above already know. Nothing here decides a distance or a key - that is what the
# families are for - so the numbers cannot drift apart between the languages. Both are
# verb-final, so there is one shape and two vocabularies.
#
# A sentence in a language that is not one of his four is not rewritten at all: it stays
# what it was, and an unknown sentence goes to the planner rather than being guessed at.

_TE_SCRIPT = re.compile(r"[\u0c00-\u0c7f]")

_TE_SCROLL = frozenset({"scroll", "skrol", "స్క్రోల్", "స్క్రాల్"})
_TE_DOWN = frozenset(
    {
        "down",
        "kindha",
        "kinda",
        "kindhaki",
        "kindaki",
        "kindhaku",
        "kindaku",
        "కింద",
        "కిందకి",
        "కిందికి",
        "కిందకు",
    }
)
_TE_UP = frozenset({"up", "paina", "paiki", "painaki", "meedhaki", "meedaki", "పైన", "పైకి", "మీదకి", "మీదికి"})
_TE_LITTLE = frozenset({"konchem", "koncham", "konchum", "కొంచెం", "కొంచం", "కొంచెము"})
_TE_LOT = frozenset({"chala", "chalaa", "చాలా"})
_TE_PAGE = frozenset({"page", "pages", "పేజీ", "పేజీలు"})
_TE_NUMBER = {
    "oka": 1,
    "okati": 1,
    "one": 1,
    "rendu": 2,
    "two": 2,
    "moodu": 3,
    "three": 3,
    "naalugu": 4,
    "four": 4,
    "aidu": 5,
    "five": 5,
    "ఒక": 1,
    "రెండు": 2,
    "మూడు": 3,
    "నాలుగు": 4,
    "ఐదు": 5,
}
_TE_CLICK = frozenset({"click", "క్లిక్", "క్లిక్కు"})
_TE_HERE = frozenset({"ikkada", "ఇక్కడ"})
_TE_DOUBLE = frozenset({"double", "డబుల్"})
_TE_RIGHT = frozenset({"right", "రైట్"})
_TE_OPEN = frozenset({"open", "ఓపెన్"})
_TE_TYPE = frozenset({"type", "టైప్"})
_TE_PRESS = frozenset({"press", "ప్రెస్"})
# Hit it, which is how a key is pressed: "enter kottu", "ctrl c kottu".
_TE_KOTTU = frozenset({"kottu", "kottandi", "కొట్టు", "కొట్టండి"})
_TE_TAB = frozenset({"tab", "tabs", "ట్యాబ్", "ట్యాబ్స్"})
_TE_NEXT = frozenset({"next", "taruvata", "taruvatha", "తరవాత", "తర్వాత"})
_TE_PREVIOUS = frozenset({"previous", "prev", "venuka", "venaka", "gatha", "వెనుక", "గత"})
_TE_CHANGE = frozenset({"marchu", "marchandi", "మార్చు", "మార్చండి"})
_TE_GO = frozenset({"vellu", "vellandi", "vellipo", "po", "poi", "వెళ్ళు", "వెళ్ళండి", "పో", "పోయి"})
_TE_REFRESH = frozenset({"refresh", "reload", "రిఫ్రెష్", "రీలోడ్"})
_TE_BACK = frozenset({"venakki", "venaki", "venakkiki", "వెనక్కి", "వెనకి", "వెనక్కు"})
_TE_FORWARD = frozenset({"mundhuki", "mundhu", "munduku", "mundhuku", "ముందుకి", "ముందుకు"})
_TE_ZOOM = frozenset({"zoom", "జూమ్"})
_TE_IN = frozenset({"in", "ఇన్"})
_TE_OUT = frozenset({"out", "ఔట్"})
_TE_UNDO = frozenset({"undo", "అన్డూ"})
_TE_NEW = frozenset({"kotha", "kotta", "new", "కొత్త"})
_TE_AGAIN = frozenset({"malli", "marala", "మళ్ళీ", "మళ్ళా"})
_TE_MORE = frozenset({"inka", "ekkuva", "ఇంకా", "ఎక్కువ"})
# The light verb that carries almost every Telugu command: the familiar form, the polite
# -ండి one, and the spellings a recogniser returns for them.
_TE_DO = frozenset(
    {
        "chey",
        "cheyyi",
        "cheyyu",
        "cheyandi",
        "cheyyandi",
        "chei",
        "cheyy",
        "చెయ్",
        "చేయ్",
        "చెయ్యి",
        "చేయి",
        "చేయు",
        "చేయండి",
        "చేయ్యండి",
        "చేసుకో",
        "చేసుకోండి",
    }
)
# The case particles. A sentence that carries one is talking about something rather than
# naming it ("anna ki reply type chey"), which is a task for the planner, not a command.
_TE_PARTICLE = frozenset(
    {"ki", "ku", "lo", "ni", "nu", "tho", "thoo", "kosam", "kooda", "కి", "కు", "లో", "ని", "ను", "తో", "కోసం"}
)
# The one that follows the thing being acted on, so a name carries it: "chrome ni open
# chey". The others say whose or where, which is not a name.
_TE_ACCUSATIVE = frozenset({"ni", "nu", "ని", "ను"})

# Hindi, in Devanagari and in the Latin letters a recogniser hands back for it. Hindi is
# verb-final like Telugu and brings its own verbs - kholo, dabao, badlo, jao, dhoondo -
# so it has the same shape below and its own words here.
_HI_SCRIPT = re.compile(r"[\u0900-\u097f]")

_HI_SCROLL = frozenset({"scroll", "skrol", "स्क्रॉल"})
_HI_DOWN = frozenset({"neeche", "niche", "nichay", "neechey", "नीचे"})
_HI_UP = frozenset({"upar", "oopar", "ऊपर", "उपर"})
_HI_LITTLE = frozenset({"thoda", "thodi", "zara", "jara", "थोड़ा", "ज़रा", "जरा"})
_HI_LOT = frozenset({"bahut", "zyada", "बहुत", "ज़्यादा", "ज्यादा"})
_HI_PAGE = frozenset({"page", "pages", "पेज"})
_HI_NUMBER = {
    "ek": 1,
    "do": 2,
    "teen": 3,
    "char": 4,
    "paanch": 5,
    "panch": 5,
    "एक": 1,
    "दो": 2,
    "तीन": 3,
    "चार": 4,
    "पांच": 5,
}
_HI_CLICK = frozenset({"click", "क्लिक"})
_HI_HERE = frozenset({"yahan", "yahaan", "yaha", "यहां", "यहाँ"})
_HI_DOUBLE = frozenset({"double", "डबल"})
_HI_RIGHT = frozenset({"right", "राइट"})
_HI_OPEN = frozenset({"kholo", "kholiye", "khol", "खोलो", "खोलिए", "खोल"})
_HI_TYPE = frozenset({"type", "टाइप"})
_HI_PRESS = frozenset({"dabao", "dabaiye", "dabaye", "दबाओ", "दबाइए"})
_HI_TAB = frozenset({"tab", "tabs", "टैब"})
_HI_NEXT = frozenset({"agla", "agli", "agle", "अगला", "अगली"})
_HI_PREVIOUS = frozenset({"pichla", "pichhla", "pichli", "पिछला", "पिछली"})
_HI_CHANGE = frozenset({"badlo", "badal", "badliye", "बदलो", "बदलिए"})
_HI_GO = frozenset({"jao", "jaiye", "ja", "जाओ", "जाइए", "जा"})
_HI_REFRESH = frozenset({"refresh", "reload", "रिफ्रेश", "रीलोड"})
_HI_BACK = frozenset({"peeche", "pichhe", "पीछे"})
_HI_FORWARD = frozenset({"aage", "आगे"})
_HI_ZOOM = frozenset({"zoom", "ज़ूम", "जूम"})
_HI_IN = frozenset({"in", "इन"})
_HI_OUT = frozenset({"out", "आउट"})
_HI_UNDO = frozenset({"undo", "अनडू", "अन्डू"})
_HI_NEW = frozenset({"naya", "nayi", "नया", "नई"})
_HI_AGAIN = frozenset({"phir", "fir", "phirse", "dobara", "फिर", "दोबारा"})
_HI_MORE = frozenset({"aur", "और"})
_HI_FIND = frozenset({"find", "dhoondo", "dhundo", "dhundho", "khojo", "ढूंढो", "ढूँढो", "खोजो"})
_HI_DO = frozenset({"karo", "kar", "kijiye", "kariye", "kardo", "करो", "कर", "कीजिए", "करिए", "करदो"})
_HI_PARTICLE = frozenset({"ko", "mein", "me", "se", "ka", "ki", "ke", "को", "में", "से", "का", "की", "के"})
_HI_ACCUSATIVE = frozenset({"ko", "को"})
# "nahi", "nahin" and "na" say the request is not wanted. "mat" is already in the shared
# refusal list, which is why it is not repeated here.
_HI_REFUSALS = frozenset({"nahi", "nahin", "na", "नहीं", "नहि", "ना"})

# Words these languages share with English. They are in the vocabulary above and they are
# also plain English, so on their own they do not make a sentence Telugu or Hindi: "scroll
# down" is an English command and must be reported as one.
_SHARED = frozenset(
    {
        "scroll",
        "skrol",
        "up",
        "down",
        "page",
        "pages",
        "click",
        "here",
        "double",
        "right",
        "open",
        "type",
        "press",
        "tab",
        "tabs",
        "next",
        "previous",
        "prev",
        "refresh",
        "reload",
        "zoom",
        "in",
        "out",
        "undo",
        "new",
        "find",
        "one",
        "two",
        "three",
        "four",
        "five",
    }
)
_TE_ONLY = (
    frozenset().union(
        _TE_SCROLL,
        _TE_DOWN,
        _TE_UP,
        _TE_LITTLE,
        _TE_LOT,
        _TE_PAGE,
        _TE_CLICK,
        _TE_HERE,
        _TE_DOUBLE,
        _TE_RIGHT,
        _TE_TAB,
        _TE_NEXT,
        _TE_PREVIOUS,
        _TE_CHANGE,
        _TE_GO,
        _TE_REFRESH,
        _TE_BACK,
        _TE_FORWARD,
        _TE_ZOOM,
        _TE_IN,
        _TE_OUT,
        _TE_UNDO,
        _TE_NEW,
        _TE_AGAIN,
        _TE_MORE,
        _TE_OPEN,
        _TE_TYPE,
        _TE_PRESS,
        _TE_KOTTU,
        _TE_DO,
        _TE_PARTICLE,
        frozenset(_TE_NUMBER),
    )
    - _SHARED
)
_HI_ONLY = (
    frozenset().union(
        _HI_SCROLL,
        _HI_DOWN,
        _HI_UP,
        _HI_LITTLE,
        _HI_LOT,
        _HI_PAGE,
        _HI_CLICK,
        _HI_HERE,
        _HI_DOUBLE,
        _HI_RIGHT,
        _HI_TAB,
        _HI_NEXT,
        _HI_PREVIOUS,
        _HI_CHANGE,
        _HI_GO,
        _HI_REFRESH,
        _HI_BACK,
        _HI_FORWARD,
        _HI_ZOOM,
        _HI_IN,
        _HI_OUT,
        _HI_UNDO,
        _HI_NEW,
        _HI_AGAIN,
        _HI_MORE,
        _HI_FIND,
        _HI_OPEN,
        _HI_TYPE,
        _HI_PRESS,
        _HI_DO,
        _HI_PARTICLE,
        _HI_REFUSALS,
        frozenset(_HI_NUMBER),
    )
    - _SHARED
)

# One tag table for both languages: a word means the same part of a command in either, and
# the phrase it is rewritten to is English, so the numbers cannot drift apart.
_TAGS: tuple[tuple[str, frozenset[str]], ...] = (
    ("scroll", _TE_SCROLL | _HI_SCROLL),
    ("down", _TE_DOWN | _HI_DOWN),
    ("up", _TE_UP | _HI_UP),
    ("little", _TE_LITTLE | _HI_LITTLE),
    ("lot", _TE_LOT | _HI_LOT),
    ("page", _TE_PAGE | _HI_PAGE),
    ("click", _TE_CLICK | _HI_CLICK),
    ("here", _TE_HERE | _HI_HERE),
    ("double", _TE_DOUBLE | _HI_DOUBLE),
    ("right", _TE_RIGHT | _HI_RIGHT),
    ("tab", _TE_TAB | _HI_TAB),
    ("next", _TE_NEXT | _HI_NEXT),
    ("previous", _TE_PREVIOUS | _HI_PREVIOUS),
    ("change", _TE_CHANGE | _HI_CHANGE),
    ("go", _TE_GO | _HI_GO),
    ("refresh", _TE_REFRESH | _HI_REFRESH),
    ("back", _TE_BACK | _HI_BACK),
    ("forward", _TE_FORWARD | _HI_FORWARD),
    ("zoom", _TE_ZOOM | _HI_ZOOM),
    ("in", _TE_IN | _HI_IN),
    ("out", _TE_OUT | _HI_OUT),
    ("undo", _TE_UNDO | _HI_UNDO),
    ("new", _TE_NEW | _HI_NEW),
    ("again", _TE_AGAIN | _HI_AGAIN),
    ("more", _TE_MORE | _HI_MORE),
    ("find", _HI_FIND),
)

_NUMBERS = {**_TE_NUMBER, **_HI_NUMBER}

# A refusal is built into the verb's ending in Telugu, and `intent.py` holds the whole
# words; these are the endings a word list cannot carry.
_TE_REFUSAL_ENDINGS = ("కండి", "కూడదు", "వద్దు", "kandi", "koodadhu", "vaddu", "oddu")


@dataclass(frozen=True)
class _Language:
    """One of the two languages he speaks besides English, as this grammar needs it.

    Both are verb-final, so the shape below is one shape; what differs is the words and
    which of them is the verb.
    """

    script: re.Pattern[str]
    script_name: str  # what the intent reports for the script
    latin_name: str  # and for the same language in Latin letters
    do: frozenset[str]  # the light verb: chey, karo
    open: frozenset[str]
    type: frozenset[str]
    press: frozenset[str]
    kottu: frozenset[str]  # hit a key: kottu, dabao
    change: frozenset[str]
    go: frozenset[str]
    find: frozenset[str]
    particles: frozenset[str]
    accusative: frozenset[str]  # the particle after the thing being acted on
    refusals: frozenset[str]
    refusal_endings: tuple[str, ...]
    only: frozenset[str]  # words only this language has
    # The case suffix a name itself can carry, as Tamil writes it ("Safari-a thira").
    # Empty for the languages whose names are written bare.
    accusative_suffixes: tuple[str, ...] = ()

    def tag_for(self, phrase: str) -> str:
        """What the intent reports this sentence was said in."""
        return self.script_name if self.script.search(phrase) else self.latin_name

    def bare(self, name: str) -> str:
        """A name without the case suffix this language writes onto it, if any."""
        for suffix in self.accusative_suffixes:
            if name.casefold().endswith(suffix.casefold()) and len(name) > len(suffix) + 1:
                return name[: -len(suffix)]
        return name


_TELUGU = _Language(
    script=_TE_SCRIPT,
    script_name="te",
    latin_name="tenglish",
    do=_TE_DO,
    open=_TE_OPEN,
    type=_TE_TYPE,
    press=_TE_PRESS,
    kottu=_TE_KOTTU,
    change=_TE_CHANGE,
    go=_TE_GO,
    find=frozenset(),
    particles=_TE_PARTICLE,
    accusative=_TE_ACCUSATIVE,
    refusals=frozenset(),
    refusal_endings=_TE_REFUSAL_ENDINGS,
    only=_TE_ONLY,
)
_HINDI = _Language(
    script=_HI_SCRIPT,
    script_name="hi",
    latin_name="hi",
    do=_HI_DO,
    open=_HI_OPEN,
    type=_HI_TYPE,
    press=_HI_PRESS,
    kottu=frozenset(),
    change=_HI_CHANGE,
    go=_HI_GO,
    find=_HI_FIND,
    particles=_HI_PARTICLE,
    accusative=_HI_ACCUSATIVE,
    refusals=_HI_REFUSALS,
    refusal_endings=(),
    only=_HI_ONLY,
)
# Tamil and Tanglish, the third verb-final language this grammar carries. The words are
# the ones the speaker in upstream#999 wrote in the phrases this build ships: pannu is
# the light verb, thira opens, azhuthu and amukku press, po goes. Nothing is guessed at
# beyond those - a Tamil sentence this grammar cannot read goes to the planner, never to
# the English families, because "type pannu" would otherwise type the word "pannu".
_TA_SCRIPT = re.compile(r"[\u0b80-\u0bff]")

_TA_OPEN = frozenset({"open", "thira", "thirakka", "திற", "திறக்க"})
_TA_PRESS = frozenset({"press", "azhuthu", "amukku", "அழுத்து", "அமுக்கு"})
_TA_TYPE = frozenset({"type", "டைப்"})
_TA_GO = frozenset({"po", "poga", "போ"})
_TA_FIND = frozenset({"thedu", "தேடு"})
_TA_DO = frozenset({"pannu", "pannunga", "pannanga", "sey", "seyya", "பண்ணு", "பண்ணுங்க", "செய்", "செய்ய"})
# The case particles that say where or to whom: a name carrying one is being talked
# about rather than named, which is the planner's business.
_TA_PARTICLE = frozenset({"la", "ku", "ல", "கு", "லே", "க்கு"})
# The particle after the thing being acted on, and the suffix form the same particle
# takes when it is written onto the name itself ("Safari-a thira").
_TA_ACCUSATIVE = frozenset({"a", "ai", "ஐ"})
_TA_ACCUSATIVE_SUFFIXES = ("-a", "-ai", "-ஐ")

_TAMIL = _Language(
    script=_TA_SCRIPT,
    script_name="ta",
    latin_name="tanglish",
    do=_TA_DO,
    open=_TA_OPEN,
    type=_TA_TYPE,
    press=_TA_PRESS,
    kottu=frozenset(),
    change=frozenset(),
    go=_TA_GO,
    find=_TA_FIND,
    particles=_TA_PARTICLE,
    accusative=_TA_ACCUSATIVE,
    refusals=frozenset(),
    refusal_endings=(),
    only=frozenset(),
    accusative_suffixes=_TA_ACCUSATIVE_SUFFIXES,
)
_LANGUAGES = (_TELUGU, _HINDI, _TAMIL)


def _tag(word: str) -> str | None:
    """What part of a command this word is, or None when it is not one of them."""
    if word in _NUMBERS:
        return "number"
    for tag, words in _TAGS:
        if word in words:
            return tag
    return None


def _canonical(words: list[str]) -> str | None:
    """The English phrase these words spell, or None when they spell nothing we know.

    Every word has to be tagged and no tag may appear twice, so "kindha paina scroll" is
    not a scroll in either direction: it goes to the planner.
    """
    tags = [_tag(word) for word in words]
    if not tags or None in tags:
        return None
    counts = Counter(tags)
    if any(count > 1 for count in counts.values()):
        return None
    kinds = set(counts)
    if "scroll" in kinds and kinds <= {"scroll", "down", "up", "little", "lot", "page", "number"}:
        if "up" in kinds and "down" in kinds:
            return None  # both directions asked for: not a scroll either way
        # A scroll with no direction said is a scroll down: that is what a person means,
        # and the other direction is one word away.
        direction = "up" if "up" in kinds else "down"
        count = next((_NUMBERS[word] for word in words if word in _NUMBERS), 0)
        if "page" in kinds:
            if count > 1:
                return f"scroll {direction} {count} pages"
            return f"scroll {direction} a page"
        if "number" in kinds:
            return f"scroll {direction} {count}"
        if "lot" in kinds:
            return f"scroll {direction} a lot"
        if "little" in kinds:
            return f"scroll {direction} a little"
        return f"scroll {direction}"
    if "click" in kinds and kinds <= {"click", "here", "double", "right"}:
        if "double" in kinds:
            return "double click"
        return "right click" if "right" in kinds else "click"
    if "tab" in kinds:
        if kinds <= {"tab", "next", "go"}:
            return "next tab"
        if kinds <= {"tab", "previous", "go"}:
            return "previous tab"
        if kinds <= {"tab", "change", "go"}:
            return "next tab"
        if kinds <= {"tab", "new"}:
            return "new tab"
    if kinds <= {"refresh"}:
        return "reload"
    if "back" in kinds and kinds <= {"back", "go"}:
        return "back"
    if "forward" in kinds and kinds <= {"forward", "go"}:
        # "go forward", not "forward": a bare forward could be an email, which is why the
        # English grammar only takes the two-word form.
        return "go forward"
    if "zoom" in kinds and kinds <= {"zoom", "in"}:
        return "zoom in"
    if "zoom" in kinds and kinds <= {"zoom", "out"}:
        return "zoom out"
    if kinds <= {"undo"}:
        return "undo"
    if kinds <= {"find"}:
        return "find"
    if "again" in kinds and kinds <= {"again", "scroll"}:
        return "again"
    if "more" in kinds and kinds <= {"more", "little", "scroll"}:
        return "a little more"
    return None


def _refused(words: list[str], language: _Language) -> bool:
    """Whether the sentence carries a refusal: "scroll chey vaddu" is not a scroll."""
    if refusal_word(" ".join(words)):
        return True
    return any(word in language.refusals or word.endswith(language.refusal_endings) for word in words)


def _language_of(words: list[str]) -> _Language | None:
    """Which of his languages this sentence is in, or None when it is none of them.

    The script decides outright. Otherwise the verb decides, because both languages put it
    last: "chrome kholo" is Hindi and "chrome open chey" is Telugu. A sentence that ends in
    no verb this grammar knows is only Telugu or Hindi if it carries a word only one of
    them has. Anything else - French, German, Spanish - is None, and an unknown sentence
    is the planner's, never a guess.
    """
    if not words:
        return None
    text = " ".join(words)
    for language in _LANGUAGES:
        if language.script.search(text):
            return language
    for language in _LANGUAGES:
        last = words[-1]
        if (
            last in language.do
            or last in language.open
            or last in language.press
            or last in language.kottu
            or last in language.change
            or last in language.go
            or last in language.find
        ):
            return language
    for language in _LANGUAGES:
        if any(word in language.only for word in words):
            return language
    return None


def _name(said: list[str], language: _Language) -> str | None:
    """An app or folder name as it was said, with the particle after it removed.

    The same limits as `_opening`, because this name ends up in the same command line: a
    name that reads like a sentence, carries a case particle, or is made of words this
    grammar already answers to is not a name.
    """
    words = list(said)
    while words and words[-1].lower() in language.accusative:
        words.pop()
    if not words:
        return None
    name = language.bare(" ".join(words))
    low = [word.lower() for word in words]
    if (
        len(name) > MAX_OPEN_CHARS
        or len(low) > 4
        or not _OPEN_NAME.match(name)
        or _ARTICLE.match(low[0])
        or _TASKY.search(name)
        or any(word in language.particles or _tag(word) for word in low)
    ):
        return None
    return name


def _typed(said: list[str], language: _Language, tag: str) -> tuple[str, str] | None:
    """`hello type chey`: the text, then the verb.

    The same rule the English lane applies to `type hello`: text that reads like a task,
    names someone, or is made of command words is left to the planner, and quoting it is
    how a person says it is text. Typing is the one family where a wrong match lands in
    whatever has focus.
    """
    if not said:
        return None
    joined = " ".join(said)
    quoted = _quoted(joined)
    body = quoted if quoted is not None else joined
    low = body.lower().split()
    if (
        not body
        or not low
        or len(body) > MAX_TYPE_CHARS
        or not body.isprintable()
        or (quoted is None and (_ARTICLE.match(low[0]) or _TASKY.search(body)))
        or any(
            word in language.particles or _tag(word) or word in language.do or word in language.press for word in low
        )
    ):
        return None
    return "type " + quote(body), tag


def _pressed(said: list[str], language: _Language, tag: str) -> tuple[str, str] | None:
    """`enter kottu`, `ctrl c dabao`, `escape chey`: the keys, then the verb.

    The chord goes through the same parser the model's own lines go through, so a key name
    this build does not know is not a match here either.
    """
    words = [word.lower() for word in said]
    if not words or len(words) > 5:
        return None
    if any(_tag(word) or word in language.do or word in language.kottu for word in words):
        return None
    combo = parse_combo("+".join(words))
    if combo is None:
        return None
    return "press " + "+".join(combo), tag


def _spoken(phrase: str, language: _Language) -> tuple[str, str] | None:
    """The English phrase a Telugu or Hindi command means, and the language it was said in.

    None for anything that is not one whole command in that language, including a sentence
    with a refusal in it: the caller then leaves the words to the planner, exactly as it
    does with a sentence it does not know in English.
    """
    said = phrase.split()
    words = [word.lower() for word in said]
    if _refused(words, language):
        return None
    tag = language.tag_for(phrase)
    verb = words[-1]
    if not (
        verb in language.do
        or verb in language.open
        or verb in language.press
        or verb in language.kottu
        or verb in language.change
        or verb in language.go
        or verb in language.find
    ):
        # No verb at all: "agla tab" and "venaka tab" are still the tab shortcut, because
        # the words are the whole sentence. Anything else without a verb is the planner's.
        core = [word for word in words if word not in language.particles]
        canonical = _canonical(core) if core else None
        return (canonical, tag) if canonical else None
    # "tab marchu" and "peeche jao": the verb is the change or the move itself, so it stays
    # in the sentence for the fixed phrases to read.
    body, body_said = (words, said) if verb in language.change or verb in language.go else (words[:-1], said[:-1])
    # The fixed phrases, with the case particles and an open word taken out: "kotha tab open
    # chey" and "naya tab kholo" are the new-tab shortcut, not an app named after the words.
    core = [word for word in body if word not in language.open and word not in language.particles]
    if core and (canonical := _canonical(core)):
        return canonical, tag
    if verb in language.press or verb in language.kottu:
        return _pressed(body_said, language, tag)  # "ctrl c kottu", "enter dabao"
    if verb in language.open:
        name = _name(body_said, language)
        return ("open " + name, tag) if name else None
    if verb in language.find:
        return "find", tag
    if verb not in language.do:
        return None
    if not body:
        return None  # "chey" on its own is not a command
    if body[-1] in language.open:  # "chrome ni open chey"
        name = _name(body_said[:-1], language)
        return ("open " + name, tag) if name else None
    if body[0] in language.open:  # "open notepad chey"
        name = _name(body_said[1:], language)
        return ("open " + name, tag) if name else None
    if body[-1] in language.type:
        return _typed(body_said[:-1], language, tag)
    if body[-1] in language.press or body[-1] in language.kottu:
        return _pressed(body_said[:-1], language, tag)
    return _pressed(body_said, language, tag)  # "escape chey", "f5 chey": one key, pressed


# -- turning an intent into the lines a session runs --------------------------


def _scaled(value: int, factor: float) -> int:
    """`value` times `factor`, at least one line, same direction."""
    if not value:
        return 0
    return int(math.copysign(max(MIN_SCROLL_PX, round(abs(value) * factor)), value))


def _scroll_line(intent: Intent, x: int, y: int, height: int) -> str:
    dy = intent.dy
    if intent.pages:
        dy = int(math.copysign(max(NOTCH_PX, round(abs(intent.pages) * height * PAGE_FRACTION)), intent.pages))
    return f"scroll {x} {y} {intent.dx} {dy}"


def _click_line(intent: Intent, x: int, y: int, pointer: tuple[int, int] | None) -> str:
    if pointer is None:
        raise InstantError(
            "Point at what to click, then hold the talk keys and say “click”: "
            "the pointer is not over the screen Drishti sees."
        )
    if intent.count == 2:
        return f"double {x} {y}"
    return f"click {x} {y}" + (" right" if intent.button == "right" else "")


def _element_line(intent: Intent, elements: Any) -> str:
    """`press #N` for a numbered click, or a refusal saying what is on the list.

    The list is the app's own, sent with the frame; it is the only thing that knows
    which numbers exist. Without it the number means nothing, and clicking the nearest
    control to a guessed position is exactly the mistake this family exists to avoid,
    so the refusal names what is missing instead of picking a point.
    """
    get = getattr(elements, "get", None)
    if get is None:
        raise InstantError(
            "There is no control list for this screen yet, so Drishti cannot tell which "
            f"control {intent.index} is. Say “click” to click where the pointer is instead."
        )
    element = get(intent.index)
    if not isinstance(element, dict):
        numbers = sorted(n for n in getattr(elements, "elements", {}) if isinstance(n, int))
        top = f" The list stops at {numbers[-1]}." if numbers else " The list is empty."
        raise InstantError(f"There is no control {intent.index} on this screen.{top}")
    if element.get("enabled") is False:
        raise InstantError(f"Control {intent.index} is greyed out, so Drishti did not click it.")
    return f"press #{intent.index}"


# A Windows path: a drive letter, a colon, then a separator. Not a scheme.
_WINDOWS_PATH = re.compile(r"^[A-Za-z]:[\\/]")


def _open_line(intent: Intent, opener: Callable[[str], str] | None = None) -> str:
    """The command line for an open, resolved to a real target when we can.

    `opener` is the session's resolver (src/drishti/opening.py): it turns "notpad"
    into the program, "yutub" into the site and "bluetooth settings" into the
    settings page, and raises InstantError with the sentence a person reads when
    nothing is close enough. Without one the name goes to the client as it always
    did, which is what the tests and the harness use.
    """
    if error := link_error(intent.text):
        raise InstantError(error)
    if len(intent.text) > MAX_LINK_CHARS:
        raise InstantError(f"open address exceeds {MAX_LINK_CHARS} characters")
    target = intent.text
    if opener is not None:
        target = opener(intent.text)
        # What the resolver returns is opened too, so an address among it gets the
        # same check: a resolver is not allowed to smuggle in a scheme the product
        # refuses. A path is not an address - "C:\\Program Files\\..." starts with
        # something that looks like a scheme and is a drive letter.
        if not _WINDOWS_PATH.match(target):
            if error := link_error(target):
                raise InstantError(error)
        if len(target) > MAX_LINK_CHARS:
            raise InstantError(f"open target exceeds {MAX_LINK_CHARS} characters")
        if _WINDOWS_PATH.match(target):
            # Forward slashes, so the path needs no escaping inside the quotes and
            # every reader of the line sees the same string. Windows takes them.
            target = target.replace("\\", "/")
    return "open " + quote(target)


def plan(
    intent: Intent,
    width: int,
    height: int,
    pointer: tuple[int, int] | None = None,
    elements: Any = None,
    opener: Callable[[str], str] | None = None,
) -> list[str]:
    """Command lines for `intent` on a frame of `width` x `height` pixels.

    `pointer` is the user's pointer in that frame's pixels, or None when it is unknown
    or outside the frame. Scrolls land at the pointer when it is known (so the pointer
    does not jump), else at the frame's centre. A click needs the pointer.

    `elements` is the app's control list for this frame, when it sent one. A numbered
    click needs it: the number is the app's own, and a line naming a control that is
    not in the list is a line the parser would reject after a turn of waiting. A
    control that is greyed out is refused here too, in words the person can read.
    """
    if width <= 0 or height <= 0:
        raise InstantError("no screen frame yet")
    if intent.kind == "element":
        return [_element_line(intent, elements)]
    if pointer is not None and not (0 <= pointer[0] < width and 0 <= pointer[1] < height):
        pointer = None
    x, y = pointer if pointer is not None else (width // 2, height // 2)
    kind = intent.kind
    if kind == "scroll":
        return [_scroll_line(intent, x, y, height)]
    if kind == "repeat":
        return [f"scroll {x} {y} {_scaled(intent.dx, intent.scale)} {_scaled(intent.dy, intent.scale)}"]
    if kind == "press":
        return ["press " + "+".join(intent.keys)]
    if kind == "type":
        return ["type " + quote(intent.text)]
    if kind == "open":
        return [_open_line(intent, opener)]
    if kind == "click":
        return [_click_line(intent, x, y, pointer)]
    raise InstantError(f"unknown instant command {kind!r}")


def pointer_in_frame(gx: float, gy: float, frame: Any, displays: dict[Any, Any]) -> tuple[int, int] | None:
    """A global Quartz point in the pixels of `frame`, or None when it is outside it.

    A cropped frame (target-app capture) carries `region` [x, y, w, h] in global
    points; a whole-display frame maps through the display's origin and size from
    `session.create`.
    """
    if not (isinstance(gx, (int, float)) and isinstance(gy, (int, float)) and math.isfinite(gx) and math.isfinite(gy)):
        return None
    region = frame.meta.get("region")
    if isinstance(region, list) and len(region) == 4 and all(isinstance(v, (int, float)) for v in region):
        ox, oy, width_pt, height_pt = region
    else:
        display = displays.get(frame.meta.get("display"))
        if not display:
            return None
        try:
            ox, oy = float(display["origin"][0]), float(display["origin"][1])
            width_pt, height_pt = float(display["width_pt"]), float(display["height_pt"])
        except (KeyError, IndexError, TypeError, ValueError):
            return None
    if not (width_pt > 0 and height_pt > 0):
        return None
    local_x, local_y = gx - ox, gy - oy
    if not (0 <= local_x < width_pt and 0 <= local_y < height_pt):
        return None
    return int(local_x * frame.width / width_pt), int(local_y * frame.height / height_pt)
