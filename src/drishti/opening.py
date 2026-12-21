"""Opening things: the shortest path from a spoken name to a window.

"Open Chrome", "notpad open chey", "yutub open chey", "bluetooth settings" - this is
the request this user makes most often, and it is the one where the screen is the
wrong route. Finding an icon and double-clicking it costs a screenshot, a plan, a
click and a wait; the shell can open the thing in about 300 ms, and nothing has to
be looked at.

Three kinds of thing he opens, and each has its own table:

* **apps** installed on this machine, from `launcher.py`'s index of the Start Menu,
  the App Paths registry key and the install roots;
* **sites** he names as a brand - "youtube", "gmail", "maps" - which are an address,
  not a search;
* **Windows settings pages**, by what they are called - "bluetooth", "wifi",
  "display" - which are `ms-settings:` links, not an app called Settings.

The rule that shapes the matching, and it is the whole design: **a wrong launch is
worse than a clear refusal.** Opening the wrong app is loud (a window he did not
ask for), it is slow to undo, and it teaches him not to trust the product. So a
name resolves when it is exact, when it is the clear best of several, or when it is
a close misspelling of exactly one thing; anything else asks which one he meant, and
a name nothing resembles is refused in one sentence that says what was looked for.

The close-misspelling rule is the part that has to survive his accent. Speech to
text writes what it hears, so "chrome" arrives as "crome", "notepad" as "notpad",
"youtube" as "yutub", "settings" as "settigs". Those are not edit-distance typos in
the usual sense: they are the same consonants with different vowels. `_skeleton`
therefore reduces a name to its consonant skeleton - c/k collapse, ph/f collapse,
doubles collapse, vowels go - and two names that share a skeleton are the same word
said twice. That is what makes "yutub" resolve and "teams" against "times" ask
instead of guessing.

Unexecuted here: `os.startfile` needs Windows. The tables, the matching, the
refusals and the sentences are tested; the launch itself is not.
"""

from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

from drishti.launcher import AppEntry

# A match has to be this good before it is a match at all.
FLOOR = 0.6
# ... and this much better than the runner-up before it is the answer rather than a
# question. Two names a hair apart are exactly the case where a guess is wrong.
MARGIN = 0.06
# A name that carries the word he said plus more ("Chrome Remote Desktop" for
# "chrome") is a worse answer than the short one, by this much per extra word.
EXTRA_WORD = 0.08
# A skeleton match needs a word this long on both sides: "tv" and "tv" is a
# coincidence, "yutub" and "youtube" is not.
SKELETON_MIN = 3

SETTINGS_HOME = "ms-settings:"


@dataclass(frozen=True)
class Target:
    """One thing that can be opened."""

    kind: str  # app | site | settings
    name: str
    target: str  # an executable, an https address, or an ms-settings: link
    aliases: tuple[str, ...] = ()
    source: str = ""
    # A site that is the thing he means even when an app of the same name is
    # installed: "mail" is Gmail in the browser, not the Windows Mail app.
    web_first: bool = False

    def names(self) -> tuple[str, ...]:
        return (self.name, *self.aliases)


# -- what he opens ----------------------------------------------------------

SITES: tuple[Target, ...] = (
    Target(
        "site",
        "YouTube",
        "https://www.youtube.com",
        ("yt", "you tube", "yutub", "youtube", "యూట్యూబ్", "యూట్యూబ", "यूट्यूब"),
        web_first=True,
    ),
    Target(
        "site",
        "YouTube Music",
        "https://music.youtube.com",
        ("yt music", "youtube music", "యూట్యూబ్ మ్యూజిక్", "यूट्यूब म्यूजिक"),
        web_first=True,
    ),
    Target(
        "site",
        "Gmail",
        "https://mail.google.com",
        ("mail", "email", "e mail", "gmail", "మెయిల్", "జీమెయిల్", "మైల్", "मेल", "जीमेल"),
        web_first=True,
    ),
    Target("site", "Google", "https://www.google.com", ("google", "గూగుల్", "गूगल"), web_first=True),
    Target(
        "site", "Google Maps", "https://maps.google.com", ("maps", "map", "మ్యాప్స్", "మ్యాప్", "मैप्स", "मैप"), web_first=True
    ),
    Target("site", "Google Drive", "https://drive.google.com", ("drive", "gdrive", "డ్రైవ్", "ड्राइव"), web_first=True),
    Target("site", "Google Docs", "https://docs.google.com", ("docs", "డాక్స్", "डॉक्स"), web_first=True),
    Target("site", "Google Sheets", "https://sheets.google.com", ("sheets", "షీట్స్", "शीट्स"), web_first=True),
    Target("site", "Google Calendar", "https://calendar.google.com", ("calendar", "క్యాలెండర్", "कैलेंडर"), web_first=True),
    Target("site", "Google Meet", "https://meet.google.com", ("meet", "మీట్", "मीट"), web_first=True),
    Target(
        "site",
        "WhatsApp",
        "https://web.whatsapp.com",
        ("whatsapp", "vatsap", "వాట్సాప్", "व्हाट्सएप", "व्हाट्सऐप"),
        web_first=True,
    ),
    Target("site", "Instagram", "https://www.instagram.com", ("insta", "ఇన్‌స్టాగ్రామ్", "इंस्टाग्राम"), web_first=True),
    Target("site", "Facebook", "https://www.facebook.com", ("fb", "ఫేస్‌బుక్", "फेसबुक"), web_first=True),
    Target("site", "X", "https://x.com", ("twitter", "ట్విట్టర్", "ट्विटर"), web_first=True),
    Target("site", "LinkedIn", "https://www.linkedin.com", ("లింక్డిన్", "लिंक्डइन"), web_first=True),
    Target("site", "GitHub", "https://github.com", ("గిట్‌హబ్", "गिटहब"), web_first=True),
    Target("site", "Stack Overflow", "https://stackoverflow.com", ("stackoverflow", "stack over flow"), web_first=True),
    Target("site", "ChatGPT", "https://chatgpt.com", ("chat gpt", "చాట్ జీపీటీ", "चैट जीपीटी"), web_first=True),
    Target("site", "Netflix", "https://www.netflix.com", ("నెట్‌ఫ్లిక్స్", "नेटफ्लिक्स"), web_first=True),
    Target("site", "Prime Video", "https://www.primevideo.com", ("prime", "అమెజాన్ ప్రైమ్", "अमेज़न प्राइम"), web_first=True),
    Target("site", "Hotstar", "https://www.hotstar.com", ("హాట్‌స్టార్", "हॉटस्टार"), web_first=True),
    Target("site", "Amazon", "https://www.amazon.in", ("amazon india", "అమెజాన్", "अमेज़न"), web_first=True),
    Target("site", "Flipkart", "https://www.flipkart.com", ("ఫ్లిప్కార్ట్", "फ्लिपकार्ट"), web_first=True),
    Target("site", "Swiggy", "https://www.swiggy.com", ("స్విగ్గీ", "स्विगी"), web_first=True),
    Target("site", "Zomato", "https://www.zomato.com", ("జొమాటో", "ज़ोमैटो"), web_first=True),
    Target("site", "IRCTC", "https://www.irctc.co.in", ("రైల్వే", "रेलवे", "train booking"), web_first=True),
    Target("site", "Telegram", "https://web.telegram.org", ("టెలిగ్రామ్", "टेलीग्राम"), web_first=True),
    # The web player, for a machine with no Spotify installed: when the app is
    # there the app wins, because an app match outranks a site that is not
    # web-first.
    Target("site", "Spotify", "https://open.spotify.com", ("స్పాటిఫై", "स्पॉटिफ़ाई")),
)

SETTINGS: tuple[Target, ...] = (
    Target(
        "settings",
        "Settings",
        SETTINGS_HOME,
        ("settings", "windows settings", "సెట్టింగ్స్", "सेटिंग्स", "सेटिंग"),
        web_first=True,
    ),
    Target(
        "settings",
        "Bluetooth settings",
        "ms-settings:bluetooth",
        ("bluetooth", "బ్లూటూత్", "ब्लूटूथ", "బ్లూటూత్ సెట్టింగ్స్", "ब्लूटूथ सेटिंग्स"),
        web_first=True,
    ),
    Target(
        "settings",
        "Wi-Fi settings",
        "ms-settings:network-wifi",
        ("wifi", "wi fi", "wireless", "వైఫై", "वाईफ़ाई", "वाईफाई"),
        web_first=True,
    ),
    Target(
        "settings", "Network settings", "ms-settings:network", ("network", "internet", "నెట్‌వర్క్", "नेटवर्क"), web_first=True
    ),
    Target(
        "settings",
        "Display settings",
        "ms-settings:display",
        ("display", "screen", "డిస్‌ప్లే", "डिस्प्ले", "स्क्रीन"),
        web_first=True,
    ),
    Target(
        "settings",
        "Sound settings",
        "ms-settings:sound",
        ("sound", "audio", "speaker", "సౌండ్", "आवाज़", "ध्वनि"),
        web_first=True,
    ),
    Target(
        "settings", "Notifications", "ms-settings:notifications", ("notifications", "నోటిఫికేషన్స్", "सूचनाएं"), web_first=True
    ),
    Target(
        "settings",
        "Installed apps",
        "ms-settings:appsfeatures",
        ("installed apps", "uninstall", "apps and features", "యాప్స్", "ऐप्स"),
        web_first=True,
    ),
    Target(
        "settings",
        "Windows Update",
        "ms-settings:windowsupdate",
        ("updates", "windows update", "update", "అప్‌డేట్స్", "अपडेट"),
        web_first=True,
    ),
    Target("settings", "Battery", "ms-settings:batterysaver", ("battery", "బ్యాటరీ", "बैटरी"), web_first=True),
    Target("settings", "Storage", "ms-settings:storagesense", ("storage", "స్టోరేజ్", "स्टोरेज"), web_first=True),
    Target(
        "settings", "Mouse settings", "ms-settings:mousetouchpad", ("mouse", "touchpad", "మౌస్", "माउस"), web_first=True
    ),
    Target("settings", "Printers", "ms-settings:printers", ("printer", "printers", "ప్రింటర్", "प्रिंटर"), web_first=True),
    Target("settings", "Accounts", "ms-settings:yourinfo", ("account", "accounts", "అకౌంట్", "अकाउंट"), web_first=True),
    Target(
        "settings",
        "Personalisation",
        "ms-settings:personalization",
        ("personalisation", "personalization", "background", "wallpaper", "వాల్‌పేపర్", "वॉलपेपर"),
        web_first=True,
    ),
    Target(
        "settings", "Date and time", "ms-settings:dateandtime", ("date and time", "clock", "టైమ్", "समय"), web_first=True
    ),
    Target(
        "settings", "Language", "ms-settings:regionlanguage", ("language", "languages", "భాష", "भाषा"), web_first=True
    ),
    Target("settings", "Power", "ms-settings:powersleep", ("power", "sleep", "పవర్", "पावर"), web_first=True),
    Target(
        "settings",
        "Default apps",
        "ms-settings:defaultapps",
        ("default apps", "default", "డిఫాల్ట్ యాప్స్", "डिफ़ॉल्ट ऐप्स"),
        web_first=True,
    ),
    Target("settings", "Taskbar", "ms-settings:taskbar", ("taskbar", "టాస్క్‌బార్", "टास्कबार"), web_first=True),
    Target(
        "settings",
        "Accessibility",
        "ms-settings:easeofaccess",
        ("accessibility", "అక్సెసిబిలిటీ", "एक्सेसिबिलिटी"),
        web_first=True,
    ),
    Target("settings", "About this PC", "ms-settings:about", ("about", "system info", "సిస్టమ్"), web_first=True),
)

# Folders he names, which are neither an app nor a page. The path is expanded when
# it is resolved, so this table is the same on every machine.
FOLDERS: tuple[Target, ...] = (
    Target(
        "folder", "Downloads", r"%USERPROFILE%\Downloads", ("downloads", "download", "డౌన్‌లోడ్స్", "डाउनलोड"), web_first=True
    ),
    Target(
        "folder",
        "Documents",
        r"%USERPROFILE%\Documents",
        ("documents", "docs folder", "my documents", "డాక్యుమెంట్స్", "डॉक्यूमेंट्स"),
        web_first=True,
    ),
    Target("folder", "Desktop", r"%USERPROFILE%\Desktop", ("డెస్క్‌టాప్", "डेस्कटॉप"), web_first=True),
    Target("folder", "Pictures", r"%USERPROFILE%\Pictures", ("pictures", "photos", "ఫోటోలు", "फोटो"), web_first=True),
    Target("folder", "Videos", r"%USERPROFILE%\Videos", ("వీడియోలు", "वीडियो"), web_first=True),
    Target("folder", "Music folder", r"%USERPROFILE%\Music", ("music folder", "పాటలు"), web_first=True),
    Target("folder", "Home folder", r"%USERPROFILE%", ("home folder", "user folder", "my files"), web_first=True),
)

# The apps that are on every Windows machine and are not always in the Start Menu
# scan: the shell's own tools. They are the ones he opens without thinking, so a
# machine whose index missed them still answers. An entry from the index wins a tie,
# because it carries the absolute path.
BUILTIN_APPS: tuple[Target, ...] = (
    Target("app", "Notepad", "notepad.exe", ("నోట్‌ప్యాడ్", "नोटपैड", "not pad"), "builtin"),
    Target("app", "Calculator", "calc.exe", ("కాలిక్యులేటర్", "कैलकुलेटर", "calc"), "builtin"),
    Target("app", "Paint", "mspaint.exe", ("పెయింట్", "पेंट", "ms paint"), "builtin"),
    Target(
        "app",
        "File Explorer",
        "explorer.exe",
        ("explorer", "ఫైల్ ఎక్స్‌ప్లోరర్", "फाइल एक्सप्लोरर", "my files", "files"),
        "builtin",
    ),
    Target("app", "Command Prompt", "cmd.exe", ("cmd", "terminal", "కమాండ్ ప్రాంప్ట్"), "builtin"),
    Target("app", "Task Manager", "taskmgr.exe", ("టాస్క్ మేనేజర్", "टास्क मैनेजर"), "builtin"),
    Target("app", "Control Panel", "control.exe", ("కంట్రోల్ ప్యానెల్", "कंट्रोल पैनल"), "builtin"),
    Target("app", "Chrome", "chrome.exe", ("గూగుల్ క్రోమ్", "క్రోమ్", "क्रोम", "google chrome"), "builtin"),
    Target("app", "Edge", "msedge.exe", ("ఎడ్జ్", "एज", "microsoft edge"), "builtin"),
    Target("app", "Word", "winword.exe", ("వర్డ్", "వర్డ్ డాక్యుమెంట్", "वर्ड", "ms word"), "builtin"),
    Target("app", "Excel", "excel.exe", ("ఎక్సెల్", "एक्सेल", "ms excel"), "builtin"),
    Target("app", "PowerPoint", "powerpnt.exe", ("పవర్‌పాయింట్", "पावरपॉइंट", "ppt"), "builtin"),
    Target("app", "Spotify", "Spotify.exe", ("స్పాటిఫై", "स्पॉटिफ़ाई", "spotfy"), "builtin"),
)

# Names said in Telugu or Hindi script for apps the machine's index lists only in
# English. The index is the machine's own truth; this is the pronunciation, which
# the machine does not know.
APP_ALIASES: dict[str, tuple[str, ...]] = {
    "chrome": ("క్రోమ్", "क्रोम", "క్రోమ్ బ్రౌజర్", "क्रोम ब्राउज़र"),
    "google chrome": ("క్రోమ్", "क्रोम"),
    "notepad": ("నోట్‌ప్యాడ్", "नोटपैड"),
    "calculator": ("కాలిక్యులేటర్", "कैलकुलेटर"),
    "paint": ("పెయింట్", "पेंट"),
    "file explorer": ("ఫైల్ ఎక్స్‌ప్లోరర్", "फाइल एक्सप्लोरर"),
    "spotify": ("స్పాటిఫై", "स्पॉटिफ़ाई"),
    "visual studio code": ("వీఎస్ కోడ్", "वीएस कोड", "vs code", "vscode"),
    "word": ("వర్డ్", "वर्ड"),
    "excel": ("ఎక్సెల్", "एक्सेल"),
    "powerpoint": ("పవర్‌పాయింట్", "पावरपॉइंट"),
    "telegram": ("టెలిగ్రామ్", "टेलीग्राम"),
    "zoom": ("జూమ్", "ज़ूम"),
    "vlc": ("వీఎల్సీ", "वीएलसी"),
    "camera": ("కెమెరా", "कैमरा"),
    "settings": ("సెట్టింగ్స్", "सेटिंग्स"),
}

# The words a sentence wraps a name in. They are stripped before matching, so
# "open the notepad app" and "notpad open chey" both become the name.
_VERBS = (
    "open",
    "opens",
    "launch",
    "start",
    "run",
    "show me",
    "go to",
    "take me to",
    "teruvu",
    "teru",
    "tey",
    "teyyi",
    "open chey",
    "open cheyyi",
    "open cheyandi",
    "chesi open",
    "kholo",
    "khol",
    "kholiye",
    "khol do",
    "chalao",
    "bajao",
    "తెరువు",
    "తెరవు",
    "తెరిచి",
    "ఓపెన్",
    "చెయ్",
    "చేయి",
    "చెయ్యి",
    "खोलो",
    "खोल",
    "खोलिए",
    "ओपन",
    "चलाओ",
    "करो",
    "दो",
)
_ARTICLES = ("the", "my", "a", "an", "please", "for me", "konchem", "कृपया", "దయచేసి")
_TAILS = (
    "app",
    "application",
    "website",
    "site",
    "page",
    "web page",
    "tab",
    "యాప్",
    "యాప్లికేషన్",
    "వెబ్సైట్",
    "ఐపేజీ",
    "ऐप",
    "एप्लिकेशन",
    "वेबसाइट",
    "lo",
    "mein",
    "లో",
    "में",
    "मे",
    "पर",
    # "settings" names a page, not a thing: "wifi settings" is about Wi-Fi. It is
    # only dropped when something is left, so "open settings" still means Settings.
    "settings",
    "సెట్టింగ్స్",
    "सेटिंग्स",
    "सेटिंग",
)


def _norm(text: str) -> str:
    """Lower case, no punctuation, one space between words."""
    lowered = (text or "").strip().lower()
    lowered = re.sub(r"[\u2018\u2019\u201c\u201d]", "", lowered)
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s\u0c00-\u0c7f\u0900-\u097f]+", " ", lowered)).strip()


def _skeleton(text: str) -> str:
    """The consonants of a name: the part speech to text keeps.

    "yutub" and "youtube" are the same word with different vowels, and so are
    "crome" and "chrome", "notpad" and "notepad", "settigs" and "settings". What
    survives an accent is the consonants, so that is what is compared. Non-Latin
    names keep their letters: a Telugu or Devanagari name is compared as written.
    """
    word = re.sub(r"[^a-z\u0c00-\u0c7f\u0900-\u097f]", "", (text or "").lower())
    if not word:
        return ""
    if re.search(r"[\u0c00-\u0c7f\u0900-\u097f]", word):
        return word
    word = word.replace("ph", "f").replace("ck", "k").replace("qu", "k")
    word = re.sub(r"c(?=[eiy])", "s", word)
    word = word.replace("c", "k").replace("q", "k").replace("z", "s").replace("x", "ks")
    word = re.sub(r"[aeiou]+", "", word)
    return re.sub(r"(.)\1+", r"\1", word)


def _bare(text: str) -> str:
    """The name inside a sentence, with the verbs, articles and tails removed.

    Punctuation is kept here, because "github.com" is an address and stripping the
    dot turns it into two words that are not one.
    """
    whole = (text or "").strip().lower()
    working = whole
    for phrase in sorted(_VERBS + _ARTICLES + _TAILS, key=len, reverse=True):
        word = phrase.strip().lower()
        if not word:
            continue
        working = re.sub(r"(?<!\w)%s(?!\w)" % re.escape(word), " ", working)
    trimmed = re.sub(r"\s+", " ", working).strip()
    if trimmed:
        return trimmed
    # Everything was a tail word: "open settings" is Settings, not nothing.
    for phrase in sorted(_VERBS + _ARTICLES, key=len, reverse=True):
        word = phrase.strip().lower()
        if word:
            whole = re.sub(r"(?<!\w)%s(?!\w)" % re.escape(word), " ", whole)
    return re.sub(r"\s+", " ", whole).strip()


def quick_name(phrase: str) -> str:
    """The executable a well-known name starts, or "", answered without the app index.

    `open "Notepad"` means launch Notepad, and the index that usually answers that is a
    walk that costs seconds cold. This asks the places Windows itself keeps the answer
    (App Paths, PATH, the standard install roots) so a name can be resolved inside a
    safety decision instead of being asked about - see `launcher.quick_lookup`.
    """
    from drishti.launcher import quick_lookup

    return quick_lookup(_bare(phrase or "").strip())


def _name_of(text: str) -> str:
    """The name inside a sentence, ready to compare: no punctuation, one space."""
    return _norm(_bare(text))


# The same two the lane beside it needs: "close chrome" is stripped and folded the
# way "open chrome" is, so the two verbs cannot disagree about what a name is.
bare = _bare
norm = _norm


def _ratio(a: str, b: str) -> float:
    import difflib

    return difflib.SequenceMatcher(None, a, b).ratio()


def _score(query: str, target: Target) -> float:
    """How well `target` answers `query`, 0..1. Never above 1."""
    best = 0.0
    skeleton = _skeleton(query)
    for name in target.names():
        candidate = _norm(name)
        if not candidate:
            continue
        if query == candidate or query.replace(" ", "") == candidate.replace(" ", ""):
            best = max(best, 1.0)
            continue
        if len(query) >= 3 and candidate.startswith(query):
            best = max(best, 0.92)
            continue
        if query in candidate.split():
            extra = max(0, len(candidate.split()) - len(query.split()))
            best = max(best, round(0.88 - EXTRA_WORD * extra, 3))
            continue
        if (
            skeleton
            and len(skeleton) >= SKELETON_MIN
            and skeleton == _skeleton(candidate)
            and min(len(_norm(candidate)), len(query)) >= SKELETON_MIN
        ):
            # The same consonants: a spelling of the same word, not a different one.
            best = max(best, 0.86)
            continue
        ratio = _ratio(query, candidate)
        if ratio >= 0.84:
            best = max(best, round(ratio * 0.95, 3))
    return round(best, 3)


def _expanded(target: Target) -> Target:
    """A folder's path with %USERPROFILE% filled in; everything else unchanged."""
    if target.kind != "folder":
        return target
    return Target(
        target.kind, target.name, os.path.expandvars(target.target), target.aliases, target.source, target.web_first
    )


@dataclass(frozen=True)
class Opened:
    """What to open, or the sentence that says why nothing will be."""

    ok: bool
    said: str
    target: Target | None = None
    score: float = 0.0
    candidates: tuple[Target, ...] = ()
    language: str = "en"


_OPENING = {
    "en": "Opening {name}.",
    "tenglish": "{name} open chestunnanu.",
    "te": "{name} తెరుస్తున్నాను.",
    "hi": "{name} खोल रहा हूँ।",
}
_WHICH = {
    "en": "Which one: {names}?",
    "tenglish": "Edu kavali: {names}?",
    "te": "ఏది కావాలి: {names}?",
    "hi": "कौन सा: {names}?",
}
_UNKNOWN = {
    "en": "I could not find anything called {name} to open. I looked for an app, a site and a settings page.",
    "tenglish": "{name} ani open cheyyaniki emi dorakaledu. App, site, settings - moodu chusanu.",
    "te": "{name} అని తెరవడానికి ఏమీ దొరకలేదు. యాప్, సైట్, సెట్టింగ్స్ - మూడూ చూశాను.",
    "hi": "{name} नाम की कोई चीज़ नहीं मिली। ऐप, साइट और सेटिंग्स, तीनों देखे।",
}


def language_of(text: str) -> str:
    """Telugu, Hindi, Tenglish or English, for the sentence that answers."""
    if re.search(r"[\u0c00-\u0c7f]", text or ""):
        return "te"
    if re.search(r"[\u0900-\u097f]", text or ""):
        return "hi"
    words = set(_norm(text).split())
    if words & {"chey", "cheyyi", "cheyandi", "kholo", "teruvu", "kavali", "chudu", "andi"}:
        return "tenglish"
    return "en"


def resolve(
    phrase: str,
    *,
    apps: Sequence[AppEntry] = (),
    language: str = "",
) -> Opened:
    """The thing to open for `phrase`, or one sentence saying why not.

    `apps` is the machine's own index (see `app_index`), passed in so the matching
    can be tested without a Windows machine. A name that is an address is an
    address: `open github.com` is the site, not a search for an app called that.
    """
    said = (phrase or "").strip()
    lang = language or language_of(said)
    name = _name_of(said)
    if not name:
        return Opened(False, _UNKNOWN.get(lang, _UNKNOWN["en"]).format(name=said or "that"), language=lang)

    # An address he spelled out is opened as written, before any table is asked.
    from drishti.open_links import instant_link

    link = instant_link(_bare(said))
    if link:
        return Opened(
            True,
            _OPENING.get(lang, _OPENING["en"]).format(name=link),
            Target("site", link, link, source="address"),
            1.0,
            language=lang,
        )

    targets: list[Target] = list(SETTINGS) + list(SITES) + list(FOLDERS)
    for entry in apps:
        spoken = APP_ALIASES.get(_norm(entry.name), ())
        targets.append(Target("app", entry.name, entry.target, tuple(entry.aliases) + spoken, entry.source))
    # After the index, so an indexed app wins a tie with the same name.
    targets.extend(BUILTIN_APPS)

    scored = [(_score(name, target), target) for target in targets]
    scored = [pair for pair in scored if pair[0] >= FLOOR]
    scored.sort(key=lambda pair: (-pair[0], pair[1].name))
    if not scored:
        return Opened(False, _UNKNOWN.get(lang, _UNKNOWN["en"]).format(name=name), language=lang)

    top_score, top = scored[0]
    exact = [pair for pair in scored if pair[0] >= 0.999]
    if len(exact) == 1:
        top_score, top = exact[0]
        return Opened(
            True, _OPENING.get(lang, _OPENING["en"]).format(name=top.name), _expanded(top), top_score, language=lang
        )
    if exact and len({_norm(pair[1].name) for pair in exact}) == 1:
        # One name, two ways to open it: the installed app is the thing he means
        # ("spotify"), and a site is the fallback for a machine without it.
        order = {"app": 0, "settings": 1, "site": 2}
        top_score, top = sorted(exact, key=lambda pair: order.get(pair[1].kind, 3))[0]
        return Opened(True, _OPENING.get(lang, _OPENING["en"]).format(name=top.name), top, top_score, language=lang)
    if exact:
        # Two exact names: the web-first site wins, because "mail" is Gmail in the
        # browser and the note says which one it opened.
        web = [pair for pair in exact if pair[1].web_first]
        if len(web) == 1:
            top_score, top = web[0]
            return Opened(True, _OPENING.get(lang, _OPENING["en"]).format(name=top.name), top, top_score, language=lang)
        # No web-first answer, but the same word said in Telugu matches both
        # "Chrome" and "Google Chrome": the shorter name is the app he means.
        if not web and len({_norm(pair[1].name) for pair in exact}) > 1:
            shortest = min(exact, key=lambda pair: (len(_norm(pair[1].name)), len(pair[1].name)))
            others = [pair for pair in exact if pair is not shortest]
            if all(len(_norm(pair[1].name)) > len(_norm(shortest[1].name)) for pair in others):
                top_score, top = shortest
                return Opened(
                    True,
                    _OPENING.get(lang, _OPENING["en"]).format(name=top.name),
                    top,
                    top_score,
                    language=lang,
                )
        scored = exact

    near = [pair for pair in scored if top_score - pair[0] < MARGIN]
    if len(near) > 1:
        names = " or ".join(pair[1].name for pair in near[:2])
        return Opened(
            False,
            _WHICH.get(lang, _WHICH["en"]).format(names=names),
            top,
            top_score,
            tuple(pair[1] for pair in near[:2]),
            lang,
        )
    return Opened(True, _OPENING.get(lang, _OPENING["en"]).format(name=top.name), top, top_score, language=lang)


# -- the machine's own list of apps ----------------------------------------

APP_CACHE_SECONDS = 24 * 60 * 60
_cache: dict[str, object] = {"apps": None, "built_at": 0.0}


_INDEX_LOCK = threading.Lock()


def app_index(
    *,
    data_dir: str | Path | None = None,
    refresh: bool = False,
    now: float | None = None,
    budget_s: float | None = None,
    quick: bool = False,
    should_stop: Any = None,
) -> list[AppEntry]:
    """Return the day-cached index; concurrent cold callers share one real scan.

    `budget_s` is how long this walk may take. None means the walk's own default, which
    is the budget a waiting request can afford; a longer one is for a retry that nobody
    is waiting on.
    """
    with _INDEX_LOCK:
        return _app_index(
            data_dir=data_dir, refresh=refresh, now=now, budget_s=budget_s, quick=quick, should_stop=should_stop
        )


def _app_index(
    *,
    data_dir: str | Path | None,
    refresh: bool,
    now: float | None,
    budget_s: float | None = None,
    quick: bool = False,
    should_stop: Any = None,
) -> list[AppEntry]:
    stamp = time.time() if now is None else now
    cached = _cache.get("apps")
    built_at: object = _cache.get("built_at") or 0
    if (
        isinstance(cached, list)
        and not refresh
        and stamp - float(built_at if isinstance(built_at, (int, float)) else 0) < APP_CACHE_SECONDS
    ):
        return cached

    path = Path(data_dir) / "apps.json" if data_dir else None
    if path is not None and path.is_file() and not refresh:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            built = float(payload.get("built_at") or 0)
            if stamp - built < APP_CACHE_SECONDS:
                entries = [
                    AppEntry(
                        name=str(row["name"]),
                        target=str(row["target"]),
                        kind=str(row.get("kind") or "app"),
                        source=str(row.get("source") or "cache"),
                        aliases=tuple(row.get("aliases") or ()),
                    )
                    for row in payload.get("entries", [])
                ]
                _cache["apps"], _cache["built_at"] = entries, built
                return entries
        except (OSError, ValueError, KeyError, TypeError):
            pass

    from drishti import launcher

    if quick:
        # The budget and the stop flag go with it: this is the walk `open <app>` waits on,
        # and it is the last one in the product that used to run with no deadline at all.
        # `None` means "the walk's own default" for the deep walk and must never mean
        # "no deadline" here: this is the walk `open <app>` waits on, and an unbounded
        # default is the fault this budget exists to end.
        entries = launcher.scan_quick(
            budget_s=launcher.SCAN_BUDGET_S if budget_s is None else budget_s,
            should_stop=should_stop,
        )
    else:
        entries = launcher.scan() if budget_s is None else launcher.scan(budget_s=budget_s, should_stop=should_stop)
    report = launcher.last_scan()
    short = report is not None and report.short
    _cache["apps"], _cache["built_at"] = entries, stamp
    # A walk its budget stopped is not the machine's list. It is kept in memory so the
    # next question does not walk again, and it is not written to the day cache: a short
    # list saved for a day would hide every app the walk never reached.
    if path is not None and not short:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps(
                    {
                        "built_at": stamp,
                        "entries": [
                            {
                                "name": entry.name,
                                "target": entry.target,
                                "kind": entry.kind,
                                "source": entry.source,
                                "aliases": list(entry.aliases),
                            }
                            for entry in entries
                        ],
                    }
                ),
                encoding="utf-8",
            )
        except OSError:
            pass
    return entries


# -- handing the target to the operating system ----------------------------


def is_uri(target: str) -> bool:
    """A page or a settings link, which the shell opens, rather than a program."""
    return bool(re.match(r"^(https?|ms-settings|mailto):", (target or "").strip(), re.I))


def is_target(target: str) -> bool:
    """Something this module resolved: a path that exists, or a page."""
    text = (target or "").strip()
    return is_uri(text) or (bool(text) and (os.path.isfile(text) or os.path.isdir(text)))


def open_uri(uri: str) -> None:
    """Open a page or a settings link with the shell's own handler.

    No command line and no shell, so a query with `&` or a quote cannot become a
    second command. Unexecuted on the build box: there is no Windows here.
    """
    if sys.platform != "win32":
        raise OSError("opening a link needs Windows")
    os.startfile(uri)  # noqa: S606


# ---------------------------------------------------------------------------
# The fixed set this is tested with: real phrasings, including the wrong ones
# ---------------------------------------------------------------------------

# (what is said, the kind it must resolve to, the name it must resolve to). Every
# row is a sentence someone would actually say to this product, and the misspelled
# rows are the point of the exercise: "crome" and "yutub" are what speech to text
# produces for a Telugu speaker saying "Chrome" and "YouTube".
SPOKEN_OPEN_SET: tuple[tuple[str, str, str], ...] = (
    # English, as said
    ("open chrome", "app", "Chrome"),
    ("open notepad", "app", "Notepad"),
    ("open youtube", "site", "YouTube"),
    ("open mail", "site", "Gmail"),
    ("open gmail", "site", "Gmail"),
    ("open whatsapp", "site", "WhatsApp"),
    ("open settings", "settings", "Settings"),
    ("open bluetooth settings", "settings", "Bluetooth settings"),
    ("open wifi settings", "settings", "Wi-Fi settings"),
    ("open display settings", "settings", "Display settings"),
    ("open sound settings", "settings", "Sound settings"),
    ("open maps", "site", "Google Maps"),
    ("open drive", "site", "Google Drive"),
    ("open calculator", "app", "Calculator"),
    ("open file explorer", "app", "File Explorer"),
    # The same, misheard: one consonant skeleton, different vowels
    ("open crome", "app", "Chrome"),
    ("open notpad", "app", "Notepad"),
    ("open yutub", "site", "YouTube"),
    ("open settigs", "settings", "Settings"),
    ("open watsapp", "site", "WhatsApp"),
    ("open gogle", "site", "Google"),
    # Tenglish, verb last
    ("chrome open chey", "app", "Chrome"),
    ("notpad open chey", "app", "Notepad"),
    ("youtube open chey", "site", "YouTube"),
    ("yt open chey", "site", "YouTube"),
    ("mail open chey", "site", "Gmail"),
    ("bluetooth settings open chey", "settings", "Bluetooth settings"),
    ("wifi settings open chey", "settings", "Wi-Fi settings"),
    ("spotify open chey", "app", "Spotify"),
    # Telugu script
    ("క్రోమ్ ఓపెన్ చెయ్", "app", "Chrome"),
    ("నోట్‌ప్యాడ్ ఓపెన్ చెయ్", "app", "Notepad"),
    ("యూట్యూబ్ ఓపెన్ చెయ్", "site", "YouTube"),
    ("సెట్టింగ్స్ ఓపెన్ చెయ్", "settings", "Settings"),
    ("బ్లూటూత్ సెట్టింగ్స్ ఓపెన్ చెయ్", "settings", "Bluetooth settings"),
    # Hindi script
    ("क्रोम खोलो", "app", "Chrome"),
    ("नोटपैड खोलो", "app", "Notepad"),
    ("यूट्यूब खोलो", "site", "YouTube"),
    ("सेटिंग्स खोलो", "settings", "Settings"),
    ("वाईफ़ाई सेटिंग्स खोलो", "settings", "Wi-Fi settings"),
    # An address is an address
    ("open github.com", "site", "https://github.com"),
)
