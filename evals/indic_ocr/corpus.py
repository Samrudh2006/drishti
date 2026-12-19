"""The frozen screens the Indic OCR eval reads, and the names it asks for.

Five tracks, nine screens each, six controls on a screen: 54 control names per track. The
labels are real UI terms in each language rather than transliterated English, because the
question is whether the reader can read a screen a Telugu or Hindi speaker actually sees.

    te      Telugu labels, Telugu names
    hi      Devanagari labels, Devanagari names
    te-en   a Telugu application's screen: three Telugu labels and three Latin ones, each
            asked for as it is drawn - which is what `tel+eng` exists for
    hi-en   the same for Hindi
    en      Latin labels, Latin names: the regression track, because a fix for Telugu that
            costs English is not a win

The screens are laid out deterministically - no randomness, no clock - so the corpus is
the same corpus on any machine. `frames/` holds the rendered pictures and their truth so
that the numbers do not move when a font or a toolkit version does.
"""

from __future__ import annotations

# Real UI terms. Telugu first because that is what the product is for.
TELUGU = [
    "సేవ్ చేయి", "రద్దు చేయి", "ఫైల్ తెరువు", "ముద్రించు", "సెట్టింగ్స్", "సహాయం",
    "వెనుకకు", "ముందుకు", "కోత", "కాపీ", "అతికించు", "శోధించు",
    "తొలగించు", "మూసివేయి", "సరే", "వర్తించు", "ఎగుమతి", "దిగుమతి",
    "సవరించు", "చూడు", "కొత్త ఫైల్", "జాబితా", "ఫోల్డర్", "డౌన్‌లోడ్",
]
HINDI = [
    "सहेजें", "रद्द करें", "फ़ाइल खोलें", "छापें", "सेटिंग्स", "सहायता",
    "पीछे", "आगे", "काटें", "प्रतिलिपि", "चिपकाएँ", "खोजें",
    "हटाएँ", "बंद करें", "ठीक है", "लागू करें", "निर्यात", "आयात",
    "संपादित करें", "देखें", "नई फ़ाइल", "सूची", "फ़ोल्डर", "डाउनलोड",
]
ENGLISH = [
    "Save", "Cancel", "Open file", "Print", "Settings", "Help",
    "Back", "Forward", "Cut", "Copy", "Paste", "Search",
    "Delete", "Close", "OK", "Apply", "Export", "Import",
    "Edit", "View", "New file", "List", "Folder", "Download",
]

HEADINGS = {
    "te": ["ఫైల్ నిర్వాహకుడు", "పరికర సెట్టింగ్స్", "పత్ర సవరణ", "చిత్ర సేవ్ చేయి", "శోధన ఫలితాలు",
           "జాబితా సెట్టింగ్స్", "నెట్‌వర్క్", "ముద్రణ", "సహాయ కేంద్రం"],
    "hi": ["फ़ाइल प्रबंधक", "उपकरण सेटिंग्स", "दस्तावेज़ संपादन", "छवि सहेजें", "खोज परिणाम",
           "सूची सेटिंग्स", "नेटवर्क", "मुद्रण", "सहायता केंद्र"],
    "en": ["File manager", "Device settings", "Document editor", "Image save", "Search results",
           "List settings", "Network", "Printing", "Help centre"],
}

NOTES = ["3 items selected", "12.4 MB free", "Connected", "1 file open", "Ready",
         "4 results", "Offline", "Last saved 12:04", "1 warning"]

TRACKS = ("te", "hi", "te-en", "hi-en", "en")


def _pick(source: list[str], screen: int, position: int) -> str:
    """A deterministic label for one slot: every screen walks the list by a different step."""
    return source[(screen * 6 + position) % len(source)]


# The two label sizes the eval is run at. 15pt is a generous desktop, 11pt is an ordinary
# one; the reader's accuracy follows glyph height, so a number without its size says little.
SIZES = (15, 11, 9)


def cases(track: str, font_pt: int = 15) -> list[dict]:
    """The nine screens of one track, in the shape `fixture.py` renders."""
    if track not in TRACKS:
        raise ValueError(f"no such track: {track}")
    out: list[dict] = []
    for screen in range(9):
        if track in ("te", "hi"):
            source = TELUGU if track == "te" else HINDI
            rows = [[_pick(source, screen, row * 3 + column) for column in range(3)] for row in range(2)]
            heading = HEADINGS[track][screen]
        elif track in ("te-en", "hi-en"):
            indic = TELUGU if track.startswith("te") else HINDI
            # A Telugu application with an English toolbar: both scripts on one screen.
            rows = [
                [_pick(indic, screen, 0), _pick(ENGLISH, screen, 0), _pick(indic, screen, 1)],
                [_pick(ENGLISH, screen, 1), _pick(indic, screen, 2), _pick(ENGLISH, screen, 2)],
            ]
            heading = f"{HEADINGS[track[:2]][screen]} / {HEADINGS['en'][screen]}"
        else:
            rows = [[_pick(ENGLISH, screen, row * 3 + column) for column in range(3)] for row in range(2)]
            heading = HEADINGS["en"][screen]
        out.append(
            {
                "name": f"{track}-{screen:02d}-{font_pt}pt",
                "font_pt": font_pt,
                "title": heading,
                "heading": heading,
                "note": NOTES[screen],
                "rows": rows,
            }
        )
    return out
