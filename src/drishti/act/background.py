"""Acting inside one window while the person keeps their pointer and their focus.

Background mode is a promise about the machine, not about the plan: a person can
keep typing in their own window, keep their pointer where it is, and Drishti still
gets its click and its text into the app it was pointed at. On Windows the only way
to keep that promise is to stop injecting input at all and post the window messages
a real mouse and keyboard would have produced straight to the target's windows.

This module is the whole of that path and nothing else: the messages, the windows
they go to, and the answer about what actually happened. Three answers exist, and
the third one is the reason the module is written this carefully:

* ``posted`` - every message went to a window the target app owns. Nothing moved:
  the pointer is where the person left it and the keyboard focus never changed.
* ``input`` - the app would not take posted messages, so the real pointer and
  keyboard carried the line out. This is a fallback, and a fallback is only honest
  when it is said out loud, so the report carries the app and the reason and the
  caller is required to pass both on.
* ``refused`` - the line cannot be carried out without taking the keyboard or the
  pointer (a chord whose modifier state has to exist, a drag, a bare move). The
  line does not run, and the report names the app and the reason.

The rule the whole design rests on: a line never falls back in silence. A person
who is told their pointer stays theirs, and then finds the pointer moved, has been
lied to by omission - the mechanism working is worth nothing if the report is not
true about when it did not.

What posting cannot do, and this module refuses instead of pretending:

* a chord (ctrl+s, cmd+space): posted messages do not change the keyboard state,
  so the target never sees the modifier held down. It needs the real keyboard.
* a drag: it is a gesture of the pointer, and the pointer does not move here.
* a bare move: the same reason, and the person would see nothing happen anyway.

Posting is also not a guarantee that the app listened. Plenty of windows ignore
posted messages - browsers with their own input handling, games, anything drawing
its own controls. The caller finds out by looking: a typed line whose field does
not hold the text, a press whose control did not change. That is the ``input``
answer, and the caller that falls back says so.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, replace
from typing import Any, Callable, Protocol, Sequence

from .events import SCROLL_PX_PER_LINE

# The window messages a real mouse and keyboard produce, and the ones posted here.
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_RBUTTONDOWN = 0x0204
WM_RBUTTONUP = 0x0205
WM_MBUTTONDOWN = 0x0207
WM_MBUTTONUP = 0x0208
WM_MOUSEWHEEL = 0x020A
WM_MOUSEHWHEEL = 0x020E
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_CHAR = 0x0102

MK_LBUTTON = 0x0001
MK_RBUTTON = 0x0002
MK_MBUTTON = 0x0010

WHEEL_DELTA = 120

# The virtual-key codes of the keys that only exist as a held state. A posted
# WM_KEYDOWN for one of these does not put the modifier into the target's keyboard
# state, so the keystroke that follows it arrives as the plain key.
MODIFIER_VKS = frozenset(
    {
        0x10,  # shift
        0x11,  # control
        0x12,  # menu (alt)
        0x5B,  # left windows
        0x5C,  # right windows
        0xA0,  # left shift
        0xA1,  # right shift
        0xA2,  # left control
        0xA3,  # right control
        0xA4,  # left menu
        0xA5,  # right menu
    }
)

# How each button's messages are named, so a caller never writes the numbers twice.
BUTTON_MESSAGES: dict[str, tuple[int, int, int]] = {
    "left": (WM_LBUTTONDOWN, WM_LBUTTONUP, MK_LBUTTON),
    "right": (WM_RBUTTONDOWN, WM_RBUTTONUP, MK_RBUTTON),
    "middle": (WM_MBUTTONDOWN, WM_MBUTTONUP, MK_MBUTTON),
}

# The three answers, as words the rest of the product compares against.
POSTED = "posted"
INPUT = "input"
REFUSED = "refused"

# The codes a caller routes on. They are the protocol's own client error codes where
# one already means this, and two new ones where nothing did.
OFF_TARGET_WINDOW = "off_target_window"
NO_TARGET_WINDOW = "no_target_window"
NEEDS_KEYBOARD = "needs_focus"
NEEDS_POINTER = "needs_focus"
POST_REFUSED = "post_refused"


@dataclass(frozen=True)
class Target:
    """The app this session acts on: its process, and which run of it.

    The pid alone is not an identity - Windows reuses pids, and an app restarted
    while a line was in flight would silently become the target of the next one.
    The process's creation time is the part that tells two runs of the same app
    apart, so a window is checked against both before anything is posted to it.
    """

    pid: int
    started: int
    name: str

    def owns(self, owner: tuple[int, int] | None) -> bool:
        return owner is not None and owner[0] == self.pid and owner[1] == self.started


@dataclass(frozen=True)
class Msg:
    """One window message, before it is posted.

    `x` and `y` are the screen point a mouse message goes to, when it carries one;
    the window is found from that point, so the coordinates the caller planned are
    the coordinates this module decides on. The lparams are packed here rather than
    at the OS call, because packing is arithmetic and arithmetic can be tested on a
    machine with no Windows on it.
    """

    kind: str  # "mouse" | "wheel" | "key" | "char" | "sleep"
    msg: int = 0
    wparam: int = 0
    lparam: int = 0
    x: float | None = None
    y: float | None = None
    vk: int = 0
    unit: int = 0
    delta: int = 0
    ms: int = 0


def point_lparam(x: int, y: int) -> int:
    """A client point packed the way Windows unpacks it: y in the high word.

    The two halves are 16-bit signed, so a window at a negative virtual-screen
    origin (a monitor to the left of the primary) still reads as its own point.
    """
    return ((y & 0xFFFF) << 16) | (x & 0xFFFF)


def key_lparam(msg: int, scan: int, extended: bool) -> int:
    """A key message's lparam: repeat 1, the scan code, and the two state bits.

    Bit 24 is the extended-key flag, bit 30 says the key was already down (so a
    key-up arrives as an up), and bit 31 is the transition itself. A message with
    these wrong is accepted by PostMessage and ignored by the control, which is the
    silent failure this packing exists to avoid.
    """
    up = 1 if msg == WM_KEYUP else 0
    return 1 | ((scan & 0xFF) << 16) | ((1 if extended else 0) << 24) | (up << 30) | (up << 31)


def wheel_wparam(delta: int) -> int:
    """The wheel delta in the high word, sign kept: negative is down and left."""
    return ((delta * WHEEL_DELTA) & 0xFFFF) << 16


def mouse_msg(msg: int, x: float, y: float, wparam: int = 0) -> Msg:
    return Msg(kind="mouse", msg=msg, wparam=wparam, x=x, y=y)


def wheel_msg(msg: int, x: float, y: float, delta: int) -> Msg:
    return Msg(kind="wheel", msg=msg, wparam=wheel_wparam(delta), x=x, y=y, delta=delta)


def key_msg(msg: int, vk: int, scan: int, extended: bool) -> Msg:
    return Msg(kind="key", msg=msg, wparam=vk, lparam=key_lparam(msg, scan, extended), vk=vk)


def char_msg(unit: int) -> Msg:
    return Msg(kind="char", msg=WM_CHAR, wparam=unit, lparam=1, unit=unit)


def sleep_msg(ms: int) -> Msg:
    return Msg(kind="sleep", ms=ms)


class Keys(Protocol):
    """The key tables a posted keystroke needs, as the platform knows them.

    A virtual-key code is a Windows fact, and so is a scan code: both come from the
    platform rather than from a table this module would have to keep in step with
    it. The actor supplies them; the tests supply their own.
    """

    def vk(self, key: str) -> int | None:
        """The virtual-key code for a canonical key name, or None when there is none."""
        ...

    def scan(self, vk: int) -> int:
        """The scan code Windows maps a virtual key to, or 0 when it has none."""
        ...

    def extended(self, vk: int) -> bool:
        """Whether the key is an extended one (arrows, Insert, the Windows keys)."""
        ...


class Desk(Protocol):
    """The desktop, as far as posting to one window needs to know it.

    Every method is a question Windows can answer or a message Windows can carry;
    nothing here moves the pointer, and there is deliberately no method that could.
    The real implementation is `drishti.act.win_post.WinDesk`; the tests drive this
    protocol with a fake that records every message.
    """

    def window_at(self, x: float, y: float) -> int:
        """The window under a screen point, or 0 when there is none."""
        ...

    def owner(self, handle: int) -> tuple[int, int] | None:
        """A window's process id and creation time, or None when it cannot be read."""
        ...

    def name(self, handle: int) -> str:
        """What a person calls the window's program: "notepad.exe (pid 4242)"."""
        ...

    def to_client(self, handle: int, x: float, y: float) -> tuple[int, int]:
        """A screen point in a window's own client coordinates."""
        ...

    def keys_to(self, target: Target) -> tuple[int, str]:
        """The window of `target` that takes keys, and why when there is none.

        The sentence is not decoration: a line that was typed into a window that cannot take
        text looks exactly like a line that was typed correctly until something reads the
        field back, and the answer has to say which window took the characters.
        """
        ...

    def post(self, handle: int, msg: Msg) -> str:
        """Post one message. Empty when Windows took it, otherwise why it did not."""
        ...


@dataclass(frozen=True)
class Report:
    """What became of one line, in the words the caller has to pass on.

    `how` is the fact; `words` is the sentence a person reads, and it is never
    empty when something other than a clean post happened. `code` is what the
    engine routes on, so a refusal ends a run for the reason it really ended.
    """

    how: str
    window: str = ""
    code: str = ""
    words: str = ""

    @property
    def fell_back(self) -> bool:
        """The app would not take the messages, so real input is the only way left."""
        return self.how == INPUT

    @property
    def refused(self) -> bool:
        return self.how == REFUSED


def posted(window: str, count: int, at: tuple[int, int] | None = None) -> Report:
    """The answer for a line whose messages Windows took.

    `at` is the point in the posted window's own coordinates. It is in the sentence
    because a posted click that missed and a posted click that landed read identically
    without it, and the person reading the log is the one who has to tell them apart.
    """
    where = f" at ({at[0]}, {at[1]}) in its own coordinates" if at else ""
    return Report(
        how=POSTED,
        window=window,
        words=f"posted {count} message{'s' if count != 1 else ''} to {window}{where}",
    )


def fell_back(window: str, because: str) -> Report:
    return Report(how=INPUT, window=window, code=POST_REFUSED, words=because)


# How long a posted click waits for the app to show something before the answer says it
# saw nothing. Long enough for a button that opens a dialog, short enough not to stall a
# line whose effect is not on the screen at all.
EVIDENCE_WINDOW_S = 1.0
POSTED_UNVERIFIED = "posted_unverified"


def unverified(window: str, count: int, at: tuple[int, int] | None = None) -> Report:
    """The messages went, and the app showed nothing either way.

    This is a fourth answer, and it exists because a click whose only effect is off the
    screen - a Save that writes a file and leaves the window identical - is a click that
    worked. Calling it a failure would abandon it and move the pointer, which is worse
    than the sentence this replaces. Calling it a clean post would be a claim nothing
    supports. So the sentence says exactly what happened, and the code says the same to
    the caller.
    """
    where = f" at ({at[0]}, {at[1]}) in its own coordinates" if at else ""
    return Report(
        how=POSTED,
        window=window,
        code=POSTED_UNVERIFIED,
        words=(
            f"posted {count} message{'s' if count != 1 else ''} to {window}{where}; "
            f"the app showed nothing either way in {EVIDENCE_WINDOW_S:.1f}s, so this is "
            f"unverified - the messages were delivered and nothing on the screen changed"
        ),
    )


def posted_unread(window: str, count: int, because: str, at: tuple[int, int] | None = None) -> Report:
    """The messages went, and nothing in the product can read the effect back.

    A typed field has a value and a clicked button has a screen to compare; a single key and
    a wheel line have neither, so their answers must not read like the ones that were seen to
    land. The count and the window are the same; the sentence carries the limit.
    """
    base = posted(window, count, at)
    return replace(base, words=f"{base.words}; {because}")


def refused(code: str, words: str) -> Report:
    return Report(how=REFUSED, code=code, words=words)


class Poster:
    """Posts one line's worth of messages to one app's windows.

    One object per line is enough: it holds no state between lines except the
    target, and a line either posts completely or reports why it did not. A click
    that half-posted (a button down with no up) is not a state anybody wants to
    leave a window in, so a failure after the first message is reported as a
    fallback and the caller carries the line out with real input, which presses
    and releases properly.
    """

    def __init__(
        self,
        desk: Desk,
        target: Target,
        keys: Keys,
        evidence: Callable[[], Any] | None = None,
    ) -> None:
        self.desk = desk
        self.target = target
        self.keys = keys
        # What the app looks like right now, if the caller can see it. A click is the one
        # line whose effect a posted message cannot report by itself, so the answer is
        # checked against the screen when the caller can read one.
        self.evidence = evidence
        self.posted_count = 0
        self.typing_handle = 0
        # The point the last mouse message carried, in the posted window's coordinates,
        # so the answer can say where the click went instead of only that it went.
        self.last_client: tuple[int, int] | None = None
        # The last window anything was posted to, for the report.
        self.window = target.name

    # -- the windows ------------------------------------------------------

    def _window_under(self, x: float, y: float) -> tuple[int | None, str]:
        """The window at a screen point when it belongs to the target.

        A point over another app is not a reason to act on that app: background
        mode is limited to one app, and a click that landed on whatever happened to
        be under the point is the exact failure this check exists to prevent. The
        refusal names both programs, because "off target" is not a sentence anyone
        can act on.
        """
        handle = self.desk.window_at(x, y)
        if not handle:
            return None, f"nothing is under ({x:.0f}, {y:.0f}), so there is no window to post to"
        if not self.target.owns(self.desk.owner(handle)):
            there = self.desk.name(handle)
            return (
                None,
                f"the point ({x:.0f}, {y:.0f}) is over {there or 'another window'}, not {self.target.name}",
            )
        return handle, ""

    def _keys_window(self) -> tuple[int, str]:
        handle, why = self.desk.keys_to(self.target)
        if not handle:
            return 0, why or f"{self.target.name} has no window open that takes keys"
        # The window is known, and so is what to say about it: a frame that took the
        # characters instead of a field in it says so, in the report rather than in a
        # read-back that fails later for a reason nobody can see.
        return handle, why

    def _client_point(self, handle: int, msg: Msg) -> Msg:
        """The same message with the point in the posted window's own coordinates.

        A mouse message carries its point in the *window's* client space, not the
        screen's: Windows unpacks the lparam as a client point, and every control
        hit-tests with it. This module carried the screen point in `x`/`y` and left
        the lparam at zero, so a posted click landed at the posted window's own
        origin - in a window with anything packed above the target, a different
        control, or nothing at all. Tk is the plain example: its window procedure
        reads the point straight out of the message
        (`Tk_PointerEvent(hwnd, LOWORD(lParam), HIWORD(lParam))`), so the wrong point
        is a click on the wrong thing and no way to tell from the report.
        """
        x = float(msg.x or 0.0)
        y = float(msg.y or 0.0)
        client_x, client_y = self.desk.to_client(handle, x, y)
        self.last_client = (int(client_x), int(client_y))
        return replace(msg, lparam=point_lparam(client_x, client_y))

    def _post_all(self, handle: int, messages: Sequence[Msg]) -> str:
        """Post every message to one window; return why it stopped, or "".

        A message Windows refuses is the app telling us it will not be driven this
        way - a window owned by an elevated process, most often - and that is a
        fallback, not a failure of the line.
        """
        for msg in messages:
            if msg.kind == "sleep":
                if msg.ms:
                    import time

                    time.sleep(msg.ms / 1000.0)
                continue
            if msg.kind in ("mouse", "wheel"):
                msg = self._client_point(handle, msg)
            why = self.desk.post(handle, msg)
            if why:
                return why
            self.posted_count += 1
        return ""

    # -- the verbs --------------------------------------------------------

    def move(self, x: float, y: float) -> Report:
        """A bare move has nothing to do here, and says so instead of doing nothing."""
        return refused(
            NEEDS_POINTER,
            f"{self.target.name}: Background mode does not move the pointer, so 'move' has nothing "
            "to carry out. A click acts where it points; run it in Drive mode if the move itself matters.",
        )

    def click(self, x: float, y: float, button: str = "left", count: int = 1) -> Report:
        down, up, flag = BUTTON_MESSAGES.get(button, BUTTON_MESSAGES["left"])
        handle, why = self._window_under(x, y)
        if handle is None:
            return refused(OFF_TARGET_WINDOW, why)
        # A real mouse arrives at a point before it goes down there, and a control that
        # tracks the pointer (every themed button, Tk's own widgets, WinForms) sets its
        # pressed state from that arrival. Posting the button down with no move before it
        # is a sequence no mouse produces, and it is the sequence a click that recorded
        # zero presses was posted as.
        messages: list[Msg] = [mouse_msg(WM_MOUSEMOVE, x, y)]
        for _ in range(max(1, count)):
            messages.append(mouse_msg(down, x, y, flag))
            messages.append(mouse_msg(up, x, y, 0))
        before = self.evidence() if self.evidence is not None else None
        why = self._post_all(handle, messages)
        if why:
            return fell_back(self.desk.name(handle), f"{self.desk.name(handle)} refused posted input: {why}")
        self.window = self.desk.name(handle)
        if before is not None and self.evidence is not None:
            after = self._wait_for_change(before)
            if after == before:
                return unverified(self.window, self.posted_count, at=self.last_client)
        return posted(self.window, self.posted_count, at=self.last_client)

    def _wait_for_change(self, before: Any) -> Any:
        """What the app looks like once it has had a moment to react, or the same thing.

        Polled rather than read once, for the same reason the typed text is polled: the
        app reacts on its own thread, and a single read straight after the post can land
        before the dialog has opened.
        """
        deadline = time.monotonic() + EVIDENCE_WINDOW_S
        while True:
            now = self.evidence() if self.evidence is not None else before
            if now != before or time.monotonic() >= deadline:
                return now
            time.sleep(0.1)

    def scroll(self, x: float, y: float, dx: int, dy: int) -> Report:
        """A wheel message at the point, in the planner's own units.

        The line carries pixel deltas, and Windows wants wheel lines: the same
        conversion the drive path makes, so a scroll of one line is one line in
        both modes. Positive dy scrolls the content down, which is a negative
        wheel delta.
        """
        handle, why = self._window_under(x, y)
        if handle is None:
            return refused(OFF_TARGET_WINDOW, why)
        lines_y = -round(dy / SCROLL_PX_PER_LINE) if dy else 0
        lines_x = -round(dx / SCROLL_PX_PER_LINE) if dx else 0
        if dy and lines_y == 0:
            lines_y = -1 if dy > 0 else 1
        if dx and lines_x == 0:
            lines_x = -1 if dx > 0 else 1
        messages: list[Msg] = []
        if lines_y:
            messages.append(wheel_msg(WM_MOUSEWHEEL, x, y, lines_y))
        if lines_x:
            messages.append(wheel_msg(WM_MOUSEHWHEEL, x, y, lines_x))
        why = self._post_all(handle, messages)
        if why:
            return fell_back(self.desk.name(handle), f"{self.desk.name(handle)} refused posted input: {why}")
        self.window = self.desk.name(handle)
        return posted_unread(
            self.window,
            self.posted_count,
            "nothing reads a wheel back, so this is unverified: the messages were delivered and "
            "nothing here saw the app scroll",
        )

    def type(self, text: str) -> Report:
        """Text as WM_CHAR, one UTF-16 unit at a time.

        A keyboard produces a character message per unit, so a character outside
        the basic plane arrives as its two surrogates, which is what the control
        expects. Nothing here presses a key: the text is the message.
        """
        handle, note = self._keys_window()
        if not handle:
            return refused(NO_TARGET_WINDOW, note)
        self.typing_handle = handle
        units = text.encode("utf-16-le")
        messages = [char_msg(units[i] | (units[i + 1] << 8)) for i in range(0, len(units), 2)]
        why = self._post_all(handle, messages)
        if why:
            return fell_back(self.desk.name(handle), f"{self.desk.name(handle)} refused posted input: {why}")
        self.window = self.desk.name(handle)
        report = posted(self.window, self.posted_count)
        # Which window took the characters, when it was not a field. The read-back that
        # happens next is the one that fails when the answer was the frame, and this is the
        # only place that can say so before it does.
        if note:
            report = replace(report, words=f"{report.words}; {note}" if report.words else note)
        return report

    def press(self, keys: Sequence[str]) -> Report:
        """One key, pressed and released, by its virtual-key code.

        A chord is refused: posted messages carry no keyboard state, so ctrl+s
        would arrive as an "s". Naming the keys and the mode is the whole sentence,
        because the person can act on it - the line is one mode away from working.
        """
        if len(keys) > 1:
            return refused(
                NEEDS_KEYBOARD,
                f"{'+'.join(keys)} is a chord: posted keys do not change the keyboard state, so "
                f"{self.target.name} would only see the last key. Run it in Drive mode to hold the keys for real.",
            )
        if not keys:
            return refused(NEEDS_KEYBOARD, "a press needs a key, and none was named")
        key = keys[0]
        vk = self.keys.vk(key)
        if vk is None:
            return refused(NEEDS_KEYBOARD, f"{key!r} has no Windows virtual-key code, so it cannot be posted")
        if vk in MODIFIER_VKS:
            return refused(
                NEEDS_KEYBOARD,
                f"pressing {key} alone holds a modifier and does nothing on its own; "
                "use hold and release, or Drive mode, for a chord.",
            )
        handle, why = self._keys_window()
        if not handle:
            return refused(NO_TARGET_WINDOW, why)
        scan = self.keys.scan(vk)
        extended = self.keys.extended(vk)
        messages = [
            key_msg(WM_KEYDOWN, vk, scan, extended),
            key_msg(WM_KEYUP, vk, scan, extended),
        ]
        why = self._post_all(handle, messages)
        if why:
            return fell_back(self.desk.name(handle), f"{self.desk.name(handle)} refused posted input: {why}")
        self.window = self.desk.name(handle)
        return posted_unread(
            self.window,
            self.posted_count,
            "nothing reads a key back, so this is unverified: the messages were delivered and "
            "nothing here saw the app act on the key",
        )

    def drag(self, points: Sequence[tuple[float, float]], button: str = "left") -> Report:
        """A drag is the pointer moving, which is the one thing this mode does not do."""
        where = points[0] if points else (0.0, 0.0)
        return refused(
            NEEDS_POINTER,
            f"{self.target.name}: a drag moves the pointer from ({where[0]:.0f}, {where[1]:.0f}) to "
            f"({points[-1][0]:.0f}, {points[-1][1]:.0f}) if there are two points, and Background mode never "
            "moves it. Run the drag in Drive mode.",
        )


def honest(observed: dict[str, object]) -> str:
    """The one sentence a person reads about how a line reached the app.

    Built from what the client reported, and only from that: a line whose client
    said nothing about the pointer gets no sentence rather than a comfortable one.
    The engine puts this in the step's detail and the journal; the pill puts the
    short form under the step.
    """
    pointer = str(observed.get("pointer") or "")
    window = str(observed.get("window") or "")
    because = str(observed.get("because") or "")
    route = str(observed.get("route") or "")
    if route == "invoke":
        # The control pressed itself. Saying "posted" here would be the same sentence for
        # two different mechanisms, and the difference is the whole point of the fix.
        return "invoked the control's own action; no pointer moved, no focus taken"
    if pointer == "untouched":
        where = f" to {window}" if window else ""
        why = f", because {route}" if route else ""
        return f"posted{where}{why}; no pointer moved, no focus taken"
    if pointer == "moved":
        why = f" ({because})" if because else ""
        return f"took the mouse and the keyboard{why}; the real pointer moved"
    return ""


def short_honest(observed: dict[str, object]) -> str:
    """The pill's version of `honest`: one line, in the row's own small type."""
    pointer = str(observed.get("pointer") or "")
    because = str(observed.get("because") or "")
    route = str(observed.get("route") or "")
    if route == "invoke":
        return "the control pressed itself"
    if pointer == "untouched":
        return "no pointer moved, and the control has no press of its own" if route else "no pointer moved"
    if pointer == "moved":
        return f"took the mouse: {because}" if because else "took the mouse"
    return ""
