"""Put text on the X clipboard, paste it, and give the clipboard back.

Typing a character that is not on the keyboard layout does not work on X11: the
spare-keycode trick delivers the press, and the application then types nothing
for a keysym outside ASCII - measured on Tk and on GTK here, so it is the
server's translation and not one toolkit's quirk. Pasting is how every X11 tool
types text it cannot press.

What this does, and what it puts back: it takes the CLIPBOARD selection, answers
the application's request with the text, sends the paste key, then hands the
selection back to whoever owned it before. The previous owner still holds its own
data, so giving the selection back restores the person's clipboard without this
module ever reading it.

The window that owns the selection lives for one paste and is destroyed after it;
requests are answered only while the paste is in flight.

The event layout is the part that is easy to get wrong, so it is written out:
a SelectionRequest carries owner, requestor, selection, target, property, time
after the common header, and a SelectionNotify has no owner - requestor is the
first field after the header. Copying the request's bytes into the notify without
shifting them sends the answer to the wrong window with the fields off by one,
which is exactly how a correct clipboard answer delivers nothing.
"""

from __future__ import annotations

import select
import struct
import time
from collections.abc import Callable

from drishti._x11 import X11

from .linux import LinuxBackend

SELECTION_REQUEST = 30
SELECTION_NOTIFY = 31

# Common header: type (int), serial (ulong), send_event (int), display (pointer).
OFF_TYPE = 0
OFF_SEND_EVENT = 16
# A SelectionRequest's own fields.
REQ_OWNER = 32
REQ_REQUESTOR = 40
REQ_SELECTION = 48
REQ_TARGET = 56
REQ_PROPERTY = 64
REQ_TIME = 72
# A SelectionNotify's own fields: no owner, so everything moves up one slot.
NOTE_REQUESTOR = 32
NOTE_SELECTION = 40
NOTE_TARGET = 48
NOTE_PROPERTY = 56
NOTE_TIME = 64

# How long to keep answering after the paste key is sent. A toolkit asks for
# TARGETS and then for the text; this covers both on a busy machine.
SERVE_S = 0.8


def _u64(event: bytes, offset: int) -> int:
    return int(struct.unpack_from("<Q", event, offset)[0])


def _i32(event: bytes, offset: int) -> int:
    return int(struct.unpack_from("<i", event, offset)[0])


def _notify_from(request: bytes, prop: int) -> bytes:
    """The SelectionNotify for this request: same event, fields shifted, property set."""
    answer = bytearray(request)
    struct.pack_into("<i", answer, OFF_TYPE, SELECTION_NOTIFY)
    struct.pack_into("<i", answer, OFF_SEND_EVENT, 1)
    struct.pack_into("<Q", answer, NOTE_REQUESTOR, _u64(request, REQ_REQUESTOR))
    struct.pack_into("<Q", answer, NOTE_SELECTION, _u64(request, REQ_SELECTION))
    struct.pack_into("<Q", answer, NOTE_TARGET, _u64(request, REQ_TARGET))
    struct.pack_into("<Q", answer, NOTE_PROPERTY, prop)
    struct.pack_into("<Q", answer, NOTE_TIME, _u64(request, REQ_TIME))
    return bytes(answer)


def paste(x: X11, text: str, send_paste: Callable[[], None]) -> bool:
    """Own CLIPBOARD, answer the application's request, paste, then give it back.

    `send_paste` posts the paste keystroke on the same display, so this module does
    not have to know which key that is on a given desktop. Returns whether an
    application asked for the text at all.
    """
    previous = x.selection_owner()
    window = x.create_window()
    targets = x.atom("TARGETS")
    utf8 = x.atom("UTF8_STRING")
    plain = x.atom("STRING")
    served = False
    try:
        x.own_selection(window)
        send_paste()
        deadline = time.monotonic() + SERVE_S
        while time.monotonic() < deadline:
            if not x.pending():
                ready, _, _ = select.select([x.connection_fd()], [], [], 0.02)
                if not ready:
                    continue
            event = x.next_event()
            if _i32(event, OFF_TYPE) != SELECTION_REQUEST:
                continue
            requestor = _u64(event, REQ_REQUESTOR)
            target = _u64(event, REQ_TARGET)
            prop = _u64(event, REQ_PROPERTY) or target
            if target == targets:
                x.set_prop(requestor, prop, x.atom("ATOM"), 32, struct.pack("<3Q", targets, utf8, plain))
            elif target == utf8:
                x.set_prop(requestor, prop, utf8, 8, text.encode("utf-8"))
            elif target == plain:
                # STRING is Latin-1 by definition; UTF-8 bytes under it make the
                # application's conversion fail, which reads as "no such form".
                try:
                    x.set_prop(requestor, prop, plain, 8, text.encode("latin-1"))
                except UnicodeEncodeError:
                    prop = 0
            else:
                prop = 0
            x.send_selection_notify(requestor, 0, 0, prop, _notify_from(event, prop))
            served = True
    finally:
        x.own_selection(previous if previous else 0)
        x.destroy_window(window)
    return served


def paste_key(backend: LinuxBackend) -> None:
    """Ctrl+V, posted through the input backend on the same display."""
    from .events import OSEvent

    backend.post(OSEvent(kind="key_down", key="control"))
    backend.post(OSEvent(kind="key_down", key="v"))
    backend.post(OSEvent(kind="key_up", key="v"))
    backend.post(OSEvent(kind="key_up", key="control"))


def type_text(x: X11, backend: LinuxBackend, text: str) -> bool:
    """Type text by pasting it; True when an application took it."""
    return paste(x, text, lambda: paste_key(backend))
