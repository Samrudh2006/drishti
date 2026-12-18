"""The floating icon as the client's face: shown on every run, and the way into setup.

The decision layer is `pill.face` (which face, what a press means, where it sits). This
is the small piece that puts it on screen in the client: build the surface the indicator
already knows how to build, show the face the reading says, and send a press to the thing
it means.

The press has one honest gap. `face.pressed` says `setup` when there is no model, and the
setup surface today is the loopback page, so a press opens the page in a browser - a tab,
which is the thing he photographed and asked to be rid of. The native panel behind the
icon is the next change; until it lands, `open_setup` is what a press does and the runner
step (`scripts/ci/icon_entry_check.py`) fails on a browser process appearing, on purpose.
That failure is the true state of the product and not something to be softened here.

Everything that draws is injected, so the routing is tested on a machine with no display:
`Indicator` is a fake in the tests, and `open_setup`/`listen` are plain callables.
"""

from __future__ import annotations

from typing import Any, Callable

from drishti import indicator as indicator_module
from ..pill import face as face_module


class Icon:
    """The icon's face and its press, over whatever surface can be built.

    `build` is the indicator factory (`indicator.build`): it opens the layered pill
    window on Windows, falls back to tkinter, and to one log line when neither can start.
    A machine with no surface at all is not an error: the icon is absent and the client
    behaves as it did.
    """

    def __init__(
        self,
        *,
        open_setup: Callable[[], None] | None = None,
        listen: Callable[[], None] | None = None,
        on_mode: Callable[[str], None] | None = None,
        on_dismiss: Callable[[], None] | None = None,
        build: Callable[..., Any] | None = None,
    ) -> None:
        self._open_setup = open_setup or (lambda: None)
        self._listen = listen or (lambda: None)
        # A mode tab on the panel asks for that mode. The panel shows the mode the
        # session is in, so this is a request, and the client decides what it can do
        # with it - the panel does not paint a mode that nothing has agreed to.
        self._on_mode = on_mode
        # What a dismissal does. The window is gone before this runs, so whatever the
        # client does here cannot leave a panel on top of the desktop with no exit.
        self._on_dismiss = on_dismiss
        self._build = build or indicator_module.build
        self._indicator: Any = None
        self.face = face_module.NO_MODEL
        # The reading this icon was last shown with. A panel reopened by the hotkey has to
        # paint the same truth it painted the first time, not an assumption about it.
        self.model_ready = False

    def show(self, *, model_ready: bool, busy: bool = False, stopped: bool = False) -> "Icon":
        """Put the icon on screen wearing the face the reading says, and return it."""
        self.model_ready = bool(model_ready)
        self.face = face_module.face_for(model_ready=model_ready, busy=busy, stopped=stopped)
        if self._indicator is None:
            self._indicator = self._build()
            # The panel's own presses: the gear opens setup, a tab asks for a mode.
            route = getattr(self._indicator, "route", None)
            if route is not None:
                route(open_setup=self._open_setup, on_mode=self._on_mode, on_dismiss=self._on_dismiss)
        self._indicator._set(self.face, "" if self.face != face_module.NO_MODEL else face_module.NO_MODEL_LINE)
        return self

    def route(
        self,
        *,
        open_setup: Callable[[], None] | None = None,
        listen: Callable[[], None] | None = None,
        on_dismiss: Callable[[], None] | None = None,
    ) -> "Icon":
        """Say where a press goes, once the setup surface exists.

        The icon is built before the page, because the page's mode is decided by the same
        reading the icon shows; so the press is routed here, after the page has a URL.
        """
        if open_setup is not None:
            self._open_setup = open_setup
        if listen is not None:
            self._listen = listen
        if on_dismiss is not None:
            self._on_dismiss = on_dismiss
        route = getattr(self._indicator, "route", None)
        if route is not None:
            route(open_setup=self._open_setup, on_mode=self._on_mode, on_dismiss=self._on_dismiss)
        return self

    def say(self, sentence: str) -> bool:
        """Put one sentence on the panel, and say whether it got there.

        A failure used to reach a person only as a message box over a panel that vanished a
        moment later, which is the complaint he made about the panel in the first place:
        the thing on screen does not tell him what happened. The panel is our window and it
        can paint the line, so the line goes on the panel. False when there is no surface
        to paint it on, and then the caller still has the box.
        """
        surface = self._indicator
        if surface is None:
            return False
        setter = getattr(surface, "_set", None)
        if setter is None:
            return False
        try:
            setter("error", sentence)
        except Exception:
            return False
        return True

    def set_mode(self, mode: str) -> None:
        """Paint the mode the session is actually in. The panel does not guess one."""
        surface = self._indicator
        setter = getattr(surface, "set_mode", None)
        if setter is None:
            return
        try:
            setter(mode)
        except Exception:
            pass

    def remember_place(self, folder: Any) -> None:
        """Keep the eye's spot in the client's state folder, and take the saved one.

        The folder is the client's, not the surface's: the client already has one for its
        markers and its logs. A surface that cannot remember a spot is not an error - the
        eye then opens where it always did.
        """
        surface = self._indicator
        setter = getattr(surface, "remember_place", None)
        if setter is None:
            return
        try:
            setter(folder)
        except Exception:
            pass

    def refuse(self, reason: str) -> None:
        """The session refused a mode: the panel says why, in the session's own words."""
        surface = self._indicator
        setter = getattr(surface, "refuse", None)
        if setter is None:
            return
        try:
            setter(reason)
        except Exception:
            pass

    def owns_point(self, x: int, y: int) -> bool:
        """Whether a press at this point landed on the icon.

        Handed to the input monitor, which must not read a press on our own strip as the
        person taking over the run.
        """
        surface = self._indicator
        ask = getattr(surface, "owns_point", None)
        if ask is None:
            return False
        try:
            return bool(ask(x, y))
        except Exception:
            return False

    def hide(self) -> None:
        """Take the panel off the screen: Esc, Alt+F4, or the hotkey a second time."""
        dismiss = getattr(self._indicator, "dismiss", None)
        if dismiss is not None:
            dismiss()

    def press(self) -> str:
        """What a press does, as the thing it opened. The runner's check reads this too."""
        wanted = face_module.pressed(self.face)
        if wanted == "setup":
            self._open_setup()
        else:
            self._listen()
        return wanted

    def close(self) -> None:
        indicator, self._indicator = self._indicator, None
        if indicator is not None:
            try:
                indicator.close()
            except Exception:  # closing is best effort; the process is going anyway
                pass
