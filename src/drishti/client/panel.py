"""The setup panel: our own window, with the page inside it, instead of a tab.

The Windows Start entry opens WebView2 over the client's own loopback page.
WebView2 must start on a main thread, so the installed client opens a render-only
child and waits for it to load the page. If the native window cannot start, the
caller can offer the same local page in the default browser instead. A running
child, or just having created a webview object, does not count as a loaded panel.
"""

from __future__ import annotations

import re
import subprocess
import sys
import threading
from typing import Any, Callable
from urllib.parse import urlsplit

TITLE = "Drishti: first run"
WINDOW_FLAG = "--internal-setup-window"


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
                import webview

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


def setup_url(url: str) -> str | None:
    """The rendering process may open only this product's loopback setup page."""
    try:
        parts = urlsplit(url)
        if parts.scheme != "http" or not 0 < (parts.port or 0) <= 65535:
            return None
        if parts.netloc != f"127.0.0.1:{parts.port}" or parts.query or parts.fragment:
            return None
        if not re.fullmatch(r"/s/[A-Za-z0-9_-]+/", parts.path):
            return None
        return url
    except ValueError:
        return None


def run_window(url: str, *, webview: Any = None) -> int:
    """Run the native GUI on this process's main thread, without a session or a lock."""
    valid = setup_url(url)
    if valid is None:
        return 2
    try:
        # The parameter carries an injected module for tests; the import gets its own
        # name so the two are not the same symbol, which mypy --strict rejects as a
        # redefinition of the argument.
        module: Any = webview
        if module is None:
            import importlib

            module = importlib.import_module("webview")

        class Controls:
            def close_setup_window(self) -> None:
                window.destroy()

        window = module.create_window(TITLE, valid, width=720, height=640, js_api=Controls())
        if not window:
            return 1

        def loaded() -> None:
            from urllib.request import ProxyHandler, Request, build_opener

            request = Request(valid + "api/native-panel-loaded", data=b"{}", headers={"Content-Type": "application/json"})
            try:
                with build_opener(ProxyHandler({})).open(request, timeout=3):
                    pass
            except OSError:
                pass  # owner already exited or cannot hear the window

        window.events.loaded += loaded
        module.start(gui="edgechromium" if sys.platform == "win32" else None)
    except Exception as exc:
        from drishti.client import applog

        applog.write(f"setup: native window did not start ({type(exc).__name__})")
        return 1
    return 0


class ProcessPanel:
    """A GUI loop cannot live on the client's worker thread. Use a render-only child."""

    def __init__(self, loaded: threading.Event) -> None:
        self._loaded = loaded
        self._process: subprocess.Popen[bytes] | None = None
        self.error = ""

    def open(self, url: str) -> bool:
        if setup_url(url) is None:
            self.error = "setup did not supply a local panel URL"
            return False
        argv = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, "-m", "drishti.client"]
        self._loaded.clear()
        try:
            self._process = subprocess.Popen([*argv, WINDOW_FLAG, url],
                                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                             stderr=subprocess.DEVNULL)
            for _ in range(80):
                if self._loaded.wait(0.1) and self.open_:
                    return True
                if not self.open_:
                    break
            self.error = "the native window did not finish loading"
            self.close()
        except (OSError, subprocess.SubprocessError) as exc:
            self.error = f"the native window could not start ({type(exc).__name__})"
        return False

    @property
    def open_(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def close(self) -> None:
        process, self._process = self._process, None
        if process is not None and process.poll() is None:
            # Give an already-requested native close a beat to release WebView's
            # renderer processes normally before forcing the helper down.
            try:
                process.wait(timeout=0.75)
                return
            except subprocess.TimeoutExpired:
                pass
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=2)


class BrowserPanel:
    """A browser accepted the loopback URL. It does not expose tab lifetime to us."""

    open_ = False

    def close(self) -> None:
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


def open_panel(
    url: str, *, panel: Panel | None = None, loaded: threading.Event | None = None
) -> Panel | ProcessPanel | None:
    """A panel showing `url`, or None when this machine cannot show one.

    None is the whole contract: the caller falls back to the page, so a machine without
    the runtime gets a tab and never a press that does nothing.
    """
    made = panel if panel is not None else (ProcessPanel(loaded) if loaded is not None else Panel())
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
