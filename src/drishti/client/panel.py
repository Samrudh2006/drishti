"""The setup panel: our own window, with the page inside it, instead of a tab.

He asked for the app's face to be a floating icon with everything reachable from it, and
the first thing a press does on a fresh install is open setup. A browser tab is what he
photographed and said no to, so setup gets a window of ours: WebView2 through `pywebview`,
loading the loopback page the client already serves. The page is not re-implemented and
the server does not change - only the container does.

Two rules, both about failing well:

* **The fallback is a fallback.** A machine without the WebView2 runtime, or a build where
  `pywebview` did not make it in, opens the page the way it did before. The caller decides
  from the return value, so a missing panel is a tab and not a dead press.
* **A panel that cannot start is not a crash.** Importing `webview` runs a COM setup on
  Windows, and a machine can have the module and no runtime. Both failures come back as
  None with a sentence, and the press still opens something.

Everything that opens a window is injected, so the decisions are tested on a box that
cannot draw one. What is written but unexecuted here is the `webview` call itself: the
runner step (`scripts/ci/icon_entry_check.py`) is what proves a window appears.
"""

from __future__ import annotations

import sys
import threading
from typing import Any, Callable

TITLE = "Drishti: first run"


class Panel:
    """One setup window, on its own thread, over the page the client already serves.

    `create` is `webview.create_window`; `start` is `webview.start`. Injected so a test can
    watch the calls. The window is created with the page's URL, which is what makes this a
    panel rather than a wrapper: nothing is handed to the shell.
    """

    def __init__(
        self,
        *,
        create: Callable[..., Any] | None = None,
        start: Callable[..., Any] | None = None,
        thread: Callable[..., Any] | None = None,
    ) -> None:
        self._create = create
        self._start = start
        self._thread_factory = thread or threading.Thread
        self._window: Any = None
        self._thread: Any = None
        self.error = ""
        self.url = ""

    def open(self, url: str, *, width: int = 720, height: int = 640) -> bool:
        """Show the panel. False with `error` set when no window can be made."""
        self.url = url
        create, start = self._create, self._start
        if create is None or start is None:
            try:
                import webview  # type: ignore[import-not-found]

                create, start = webview.create_window, webview.start
            except Exception as exc:  # no pywebview in this build, or no runtime
                self.error = f"the setup window cannot start ({type(exc).__name__}: {exc})"
                return False
        try:
            self._window = create(TITLE, url, width=width, height=height)
        except Exception as exc:
            self.error = f"the setup window could not be made ({type(exc).__name__}: {exc})"
            return False
        # `webview.start` blocks until the window closes, so it runs on its own thread and
        # the client's session keeps going while the person reads the page.
        self._thread = self._thread_factory(target=self._run, args=(start,), daemon=True)
        self._thread.start()
        return True

    def _run(self, start: Callable[..., Any]) -> None:
        try:
            start()
        except Exception as exc:
            self.error = f"the setup window closed with an error ({type(exc).__name__}: {exc})"

    @property
    def open_(self) -> bool:
        return self._window is not None and not self.error

    def close(self) -> None:
        window, self._window = self._window, None
        if window is None:
            return
        try:
            window.destroy()
        except Exception:  # already closed by the person: not a failure
            pass


def _why(error: str) -> str:
    """Which of the three it was, named, so the next reader does not have to trace it.

    Three things stop a panel and they need different fixes: pywebview is not importable
    (a packaging miss), the window could not be created (usually the WebView2 runtime is
    not on this machine), or something else entirely. "The panel did not start" sends the
    next person down the same trace this sentence exists to save them.
    """
    if not error:
        return "no reason given"
    if "cannot start" in error:
        return f"pywebview could not be imported in this build - {error}"
    if "could not be made" in error:
        return f"no window could be created, usually a missing WebView2 runtime - {error}"
    return error


def open_panel(url: str, *, panel: Panel | None = None) -> Panel | None:
    """A panel showing `url`, or None when this machine cannot show one.

    None is the whole contract: the caller falls back to the page, so a machine without
    the runtime gets a tab and never a press that does nothing.
    """
    made = panel or Panel()
    if made.open(url):
        return made
    # The reason goes to stderr rather than only into `error`, because the caller falls back
    # to a tab and the tab is indistinguishable from a defect when nothing says why. On the
    # icon-entry runner the difference between "pywebview is not in this build" and "the
    # WebView2 runtime is not on this machine" is the whole diagnosis, and it was invisible.
    sentence = f"the setup window did not open: {_why(made.error)}"
    print(sentence, file=sys.stderr)
    from drishti.client import applog

    applog.write(sentence)
    return None
