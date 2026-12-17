"""Instant commands: the small English grammar Drishti answers before any model call.

    open <app, folder or address>   -> open "<name>"
    scroll up|down [N]              -> scroll X Y 0 DY   (a notch is 3 lines; three by default)
    scroll down a page | page down  -> scroll X Y 0 DY   (a page is 85% of the frame height)
    next tab | previous tab         -> press control+tab | press control+shift+tab
    zoom in | zoom out              -> press cmd+= | press cmd+-   (ctrl on Windows and Linux)
    find | go back | go forward | reload | new tab | undo, and the Spanish phrasings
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

The phrases are the four languages Drishti speaks: English, Telugu script, Hindi
script, and the romanized Telugu-English he actually talks in. A phrase in any other
language is not guessed at - it falls through to the model, which can read it.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any, Callable

from drishti.engine.keys import parse_combo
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
_POLITE = re.compile(r"^(?:please\s+|hey\s+drishti[,\s]+|drishti[,\s]+|can you\s+|could you\s+)+", re.I)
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
        r"|abr[ea]\s+(?:la\s+)?barra\s+de\s+b[uú]squeda|buscar\s+en\s+(?:la|esta)\s+p[aá]gina"
    ),
    "back": r"(?:go\s+)?back|go\s+back\s+a\s+page|(?:ir\s+)?atr[aá]s|vuelve\s+atr[aá]s|volver(?:\s+atr[aá]s)?|regresar",
    "forward": r"go\s+forward|(?:ir\s+)?adelante|avanzar",  # a bare "forward" could mean an email
    "reload": (
        r"(?:reload|refresh)(?:\s+(?:the|this)\s+page)?"
        r"|(?:recarga|recargar|actualiza|actualizar)(?:\s+(?:la|esta)\s+p[aá]gina)?"
    ),
    "new_tab": r"(?:open\s+)?(?:a\s+)?new\s+tab|(?:abr[ea]\s+)?(?:una\s+)?nueva\s+pesta[nñ]a",
    "undo": r"undo(?:\s+(?:that|it|this))?|deshac(?:er|e)(?:\s+eso)?",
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
    """
    if not isinstance(text, str) or "\n" in text.strip() or len(text) > MAX_TYPE_CHARS + 16:
        return None
    request = _POLITE.sub("", text.strip())
    if please := _PLEASE_SUFFIX.search(request):
        request = request[: please.start()].rstrip().removesuffix(",")
    if address := _address(request):
        return address
    phrase = request.replace("’", "'").rstrip(" .!").strip()
    if not phrase:
        return None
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


def _open_line(intent: Intent) -> str:
    if error := link_error(intent.text):
        raise InstantError(error)
    if len(intent.text) > MAX_LINK_CHARS:
        raise InstantError(f"open address exceeds {MAX_LINK_CHARS} characters")
    return "open " + quote(intent.text)


def plan(
    intent: Intent,
    width: int,
    height: int,
    pointer: tuple[int, int] | None = None,
    elements: Any = None,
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
        return [_open_line(intent)]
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
