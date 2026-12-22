"""When to read the frame as text, and what the table says about where it came from.

`structure/ocr.py` reads a picture. This is the seat it sits in: the same question a
session already asks of UI Automation and AT-SPI - what is on this screen - answered
by two readers instead of one, in the order that gives the better answer first.

The order is not a preference. The tree, when there is one, names a control the app
itself says is a control, with the patterns it supports and the value it holds; a word
in a picture has none of that. So the tree answers first, and the picture answers in
exactly three cases:

* the tree came back empty - a canvas, a game, a remote desktop, an Electron window
  that publishes nothing;
* the tree came back with nothing a person presses - a window whose only rows are
  panes, documents and labels, which is what a self-drawn UI reports;
* a name the person used was not in the tree (`asked`), which is the one case that
  needs a name and so cannot be decided by this module alone. The caller passes it.

Everywhere else the picture is not read at all, so an ordinary app pays nothing: no
process, no second, no OCR.

What a run must be able to say afterwards is which reader made the table, because
"it clicked the wrong Save" has a different answer depending on whether it pressed a
control the app named or a word it read in a picture. That is carried three ways, all
of them already in the product: the table id names the reader (`uia+ocr-42`), the row
itself has role ``text`` where a control has a role, and the log line says how many
rows each reader gave. A sentence a person hears comes from the row's role, through
`engine.commands.element_describe`, so nothing new had to be taught to speak it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

from . import ocr
from .elements import Element, ROLE_ACTIONS

# The tag each tree reader answers to, for the table id and the log line.
TREE_TAGS = {"win32": "uia", "linux": "atspi"}

# The actions that mean "a person presses this", as opposed to the ones that mean "this
# is a surface" - scrolling a pane, focusing a window, typing into a document. The
# difference decides both questions here: a window whose tree has no pressable control
# is a window a picture has to read, and a word inside a pressable control is that
# control's label rather than a second row.
PRESSABLE_ACTIONS = frozenset({"click", "toggle", "select", "expand"})


def _pressable(element: Any) -> bool:
    """Whether this row is something a person presses, rather than a surface around one.

    Read the way every other caller reads a reader's element: by attribute, with the
    role as the fallback. A test double that carries `title` and a box and no actions is
    a row from a reader that did not report them, not a broken row.
    """
    actions = getattr(element, "actions", None) or frozenset()
    if actions & PRESSABLE_ACTIONS:
        return True
    role = str(getattr(element, "role", "") or "").strip().lower()
    return bool(ROLE_ACTIONS.get(role, frozenset()) & PRESSABLE_ACTIONS)


def _name_of(element: Any) -> str:
    """An element's name, from either spelling the readers and their doubles use."""
    return str(getattr(element, "name", None) or getattr(element, "title", "") or "").strip()


def tree_tag(platform: str | None) -> str:
    """`uia` or `atspi`, the name this platform's tree reader answers to."""
    which = (platform or "").lower()
    if which.startswith("win"):
        return TREE_TAGS["win32"]
    if which.startswith("linux"):
        return TREE_TAGS["linux"]
    return "tree"


def needs_ocr(tree: Sequence[Element], *, asked: str = "") -> bool:
    """Whether a picture has to be read for this screen, and why.

    `asked` is the name a person used. When it is given, the tree is only enough if it
    carries that name on something a person can act on; a name that is nowhere in the
    tree is the case OCR exists for, and it is answered here rather than at each caller.
    """
    if not tree:
        return True
    controls = [element for element in tree if _pressable(element)]
    if not controls:
        return True
    if asked:
        wanted = " ".join(asked.split()).casefold()
        if not any(wanted and wanted in " ".join(_name_of(element).split()).casefold() for element in controls):
            return True
    return False


def _inside(box: Sequence[int], container: Sequence[int]) -> bool:
    """Whether `box`'s centre lies inside `container`: the word is drawn on the control.

    Both are a rect's `as_list()` - a list of four - so the parameter is a sequence
    rather than a tuple: the type says what the function needs, four numbers in order,
    not the container the caller happened to build.
    """
    x, y, w, h = box[0], box[1], box[2], box[3]
    cx, cy = x + w // 2, y + h // 2
    left, top, width, height = container[0], container[1], container[2], container[3]
    return left <= cx < left + width and top <= cy < top + height


def merge(tree: Iterable[Element], text: Iterable[Element], *, limit: int = ocr.MAX_RUNS) -> list[Element]:
    """The tree's rows, then the words a picture added where the tree said nothing.

    The tree's own rows keep their order and their numbers: a `press #4` written
    against yesterday's table must still mean the same control, so nothing is
    renumbered and nothing is sorted. A word is dropped when its centre falls inside a
    control the tree already named - that word is that control's label, and offering it
    again would turn one Save button into a two-row question - and kept when it falls
    inside a pane, a document or a canvas, which is where a picture is the only reader.
    """
    kept_tree = list(tree)
    controls = [
        rect.as_list()
        for element in kept_tree
        if (rect := getattr(element, "rect", None)) is not None and _pressable(element) and _name_of(element)
    ]
    out = list(kept_tree)
    added = 0
    for element in text:
        if added >= max(1, limit):
            break
        rect = element.rect
        if rect is None:
            continue
        box = rect.as_list()
        if any(_inside(box, container) for container in controls):
            continue
        out.append(element)
        added += 1
    return out


@dataclass(frozen=True)
class Read:
    """One screen, as it was read: the rows, which readers gave them, and any sentence.

    `source` is the answer to "which reader made this table" - `uia`, `atspi`, `ocr`,
    `uia+ocr`, `atspi+ocr`. `note` is set only when a reader could not run and the
    reason is worth saying to a person (a missing binary, a missing language pack); it
    is never a substitute for an empty table, because an empty table is a claim.
    """

    elements: list[Element] = field(default_factory=list)
    source: str = ""
    tree: int = 0
    words: int = 0
    note: str = ""
    # The packs the picture was read with, when a picture was read: `tel+eng` on a Telugu
    # screen. Kept because "it read the wrong thing" and "it read with the wrong pack"
    # look the same in a table and are not the same bug.
    pack: str = ""

    @property
    def read_any(self) -> bool:
        return bool(self.elements)

    def line(self) -> str:
        """The log line for this read: how many rows each reader gave."""
        if self.source.endswith("+ocr") or self.source == "ocr":
            said = f"read by {self.source}: {self.tree} from the tree, {self.words} from the picture"
            if self.pack:
                said += f" ({ocr.pack_names(self.pack)})"
        else:
            said = f"read by {self.source or 'nothing'}: {self.tree} from the tree"
        return said + (f" ({self.note})" if self.note else "")


def read_screen(
    reader: Any,
    frame: Any,
    *,
    root: Any = None,
    display: Any = None,
    platform: str | None = None,
    asked: str = "",
    lang: str = "",
    requested: str = "",
    force: bool = False,
    limit: int = ocr.MAX_RUNS,
) -> Read:
    """The screen's rows: the tree first, the picture when the tree cannot answer.

    `reader` is any object with `read()` - the session's `ProcessReader`, an
    `AtspiReader`, or None on a desktop with no tree reader at all. A reader that
    raises is not caught here: a tree that died is the session's to report
    (`structure/reader_process.py` says how), and swallowing it would make a dead
    helper look like an empty window.

    `frame` is the picture the model was shown (`engine.types.Frame`), and its own
    `jpeg` bytes are what the OCR reader reads - so the boxes describe the same picture
    the model is looking at, which is what makes the two agree.

    `requested` is the language the person asked in, when the caller knows it. `asked` -
    the name they used - is the better answer when its letters say so, so it wins: a name
    written in Telugu is a screen with Telugu on it, whatever the session is set to.
    """
    tag = tree_tag(platform)
    language = ocr.language_of(asked) or requested
    # `root` is the window to read. A client told to act in one app passes that app's
    # window: without it the read answered about whatever was in front, so a session
    # whose client was given `--target-app drishti-click-probe` was shown a browser's tab
    # strip and pressed it - the v0.3.4 tag run, step 7, "a tab named TabView".
    if reader is None:
        tree: list[Element] = []
    elif root is None:
        # The front window: the call shape every reader has had, kept for the readers
        # that take no argument at all.
        tree = list(reader.read())
    else:
        tree = list(reader.read(root))
    # A reader that ran and found nothing is not a window with nothing on it. Carried as a
    # sentence from here on, so no caller can report an empty table as a read that
    # succeeded - `elements: 0` with no reason is the failure that looks like a model that
    # could not work the window.
    empty_note = ""
    if reader is not None and not tree:
        from drishti.elements import EMPTY_TREE_NOTE

        empty_note = EMPTY_TREE_NOTE
    if not force and not needs_ocr(tree, asked=asked):
        return Read(tree, tag if reader is not None else "", len(tree), 0, note=empty_note)
    image = getattr(frame, "jpeg", b"") if frame is not None else b""
    if not image:
        # Nothing to read: no frame has arrived yet. The tree is the whole answer, and
        # the absence of a picture is not a claim that the screen is blank.
        return Read(tree, tag if reader is not None else "", len(tree), 0, note=empty_note)
    try:
        rows = ocr.read_frame(image, frame=frame, display=display, lang=lang, requested=language, limit=limit)
    except ocr.OcrUnavailable as exc:
        return Read(tree, tag if reader is not None else "", len(tree), 0, note=exc.sentence)
    if not rows:
        return Read(tree, tag if reader is not None else "", len(tree), 0, note=empty_note)
    merged = merge(tree, rows, limit=limit)
    source = f"{tag}+ocr" if reader is not None and tree else "ocr"
    return Read(merged, source, len(tree), len(merged) - len(tree), pack=ocr.language(language) if not lang else lang)
