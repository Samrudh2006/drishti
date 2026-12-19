"""Driving a Chromium browser through its own debugging protocol.

Pixels are a last resort. A browser will tell you exactly what is on the page -
every element, its role, its name, its box, and a selector that finds it again -
and it will accept a click or a keystroke as a command. Nothing needs to be
visible, nothing needs to be in front, and the operating system's focus never
enters into it, which is the whole point: the user keeps typing in whatever they
were typing in.

This is the second resolver in the structure order (after an app's own HTTP
surface, before UIA, before pixels). It speaks CDP directly over a WebSocket: no
extra dependency, and the same code works against the user's Chrome, an Electron
app, or a headless browser in a test.

Everything here runs on Linux against headless Chrome, which is where it is
tested. The only Windows-specific thing is finding the browser executable.
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Iterable

from ..structure.elements import Element, Rect

CHROME_CANDIDATES = (
    "google-chrome",
    "google-chrome-stable",
    "chromium",
    "chromium-browser",
    "chrome",
    "msedge",
    "microsoft-edge",
)
WINDOWS_CANDIDATES = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
)


def _version_text(path: str, timeout: float = 5.0) -> str:
    """What `--version` says, or why it would not say anything."""
    try:
        done = subprocess.run(  # noqa: S603 - the resolved browser, fixed argument
            [path, "--version"], capture_output=True, text=True, timeout=timeout, check=False
        )
    except Exception as exc:
        return f"--version could not run ({type(exc).__name__}: {exc})"
    text = (done.stdout or "").strip() or (done.stderr or "").strip()
    return text or f"--version printed nothing (exit {done.returncode})"


def _explain(path: str, says: str, stderr: Any, lines: int = 8) -> str:
    """The executable, what it says it is, and the first thing it complained about.

    A launch that fails with "the port never opened" tells nobody anything. These
    three facts are what turn the next failure into a diagnosis: which browser was
    found, which version it claims, and its own words about why it stopped.
    """
    try:
        stderr.seek(0)
        said = stderr.read().decode("utf-8", errors="replace").strip().splitlines()[:lines]
    except Exception:
        said = []
    return (
        f"executable {path}; {says}; "
        + ("stderr: " + " | ".join(line.strip() for line in said if line.strip()) if said else "stderr: nothing")
    )


class BrowserUnavailable(RuntimeError):
    """No Chromium to drive, or it would not start."""


class CdpError(RuntimeError):
    """The browser refused a command."""


def find_browser() -> str | None:
    """The first Chromium on this machine, wherever it usually lives."""
    for name in CHROME_CANDIDATES:
        path = shutil.which(name)
        if path:
            return path
    for path in WINDOWS_CANDIDATES:
        if os.path.exists(path):
            return path
    return None


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@dataclass
class Chrome:
    """A browser process we started, and can stop."""

    port: int
    process: subprocess.Popen[bytes]
    profile: str
    ws_url: str
    version: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def launch(
        cls,
        *,
        executable: str | None = None,
        headless: bool = True,
        timeout: float = 15.0,
        extra_args: Iterable[str] = (),
    ) -> Chrome:
        path = executable or find_browser()
        if not path:
            raise BrowserUnavailable("no Chromium found on this machine")
        port = free_port()
        profile = tempfile.mkdtemp(prefix="drishti-chrome-")
        args = [
            path,
            f"--remote-debugging-port={port}",
            f"--user-data-dir={profile}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-background-networking",
            "--disable-gpu",
            *(["--headless=new"] if headless else []),
            # Chrome refuses to run as root without this; harmless otherwise.
            *(["--no-sandbox"] if (hasattr(os, "geteuid") and os.geteuid() == 0) else []),
            *extra_args,
            "about:blank",
        ]
        # What the browser says when it will not start is the only thing that
        # explains a port that never opened, so it is kept rather than discarded.
        says = _version_text(path)
        stderr = tempfile.TemporaryFile()  # noqa: SIM115 - closed with the process
        process = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=stderr)
        deadline = time.monotonic() + timeout
        version: dict[str, Any] = {}
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise BrowserUnavailable(
                    f"the browser exited while starting (exit {process.returncode}): "
                    f"{_explain(path, says, stderr)}"
                )
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=1) as response:
                    version = json.loads(response.read().decode("utf-8"))
                break
            except Exception:
                time.sleep(0.1)
        if not version:
            process.kill()
            raise BrowserUnavailable(f"the browser never opened its debugging port: {_explain(path, says, stderr)}")
        return cls(port=port, process=process, profile=profile, ws_url=str(version["webSocketDebuggerUrl"]), version=version)

    def page_ws_url(self, url: str = "about:blank") -> str:
        """A new tab, and the WebSocket that drives it."""
        # The tab URL is a query parameter, so it has to be encoded: a data URL
        # with a space in it is otherwise rejected before the browser sees it.
        target_url = urllib.parse.quote(url, safe=":/?#[]@!$&'()*+,;=%~")
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}/json/new?{target_url}", method="PUT")
        with urllib.request.urlopen(request, timeout=5) as response:
            target = json.loads(response.read().decode("utf-8"))
        return str(target["webSocketDebuggerUrl"])

    def close(self) -> None:
        try:
            self.process.terminate()
            self.process.wait(timeout=5)
        except Exception:
            try:
                self.process.kill()
            except Exception:
                pass
        shutil.rmtree(self.profile, ignore_errors=True)


# What we ask the page for. One expression, one round trip: the DOM walk happens
# inside the browser, which is why this stays fast on a big page.
_READ_DOM = r"""
(() => {
  const INTERACTIVE = new Set(['A','BUTTON','INPUT','TEXTAREA','SELECT','OPTION','SUMMARY']);
  const ROLES = {
    A:'link', BUTTON:'button', INPUT:'edit', TEXTAREA:'edit', SELECT:'combobox',
    OPTION:'listitem', H1:'text', H2:'text', H3:'text', P:'text', SPAN:'text',
    LI:'listitem', UL:'list', OL:'list', NAV:'group', HEADER:'group', FOOTER:'group',
    MAIN:'group', FORM:'group', TABLE:'datagrid', TR:'listitem', TD:'text', TH:'text',
    IMG:'image', LABEL:'text', DIALOG:'window', IFRAME:'document', BODY:'document',
    DIV:'group', SECTION:'group', ARTICLE:'group', ASIDE:'group', DETAILS:'group',
    CANVAS:'image', VIDEO:'image', AUDIO:'image', H4:'text', H5:'text', H6:'text'
  };
  const roleOf = (el) => {
    const explicit = (el.getAttribute('role') || '').toLowerCase();
    if (explicit) return explicit;
    const tag = el.tagName;
    if (tag === 'INPUT') {
      const type = (el.getAttribute('type') || 'text').toLowerCase();
      if (type === 'checkbox') return 'checkbox';
      if (type === 'radio') return 'radio';
      if (type === 'submit' || type === 'button' || type === 'reset') return 'button';
      if (type === 'range') return 'slider';
      if (type === 'search') return 'edit';
      return 'edit';
    }
    return ROLES[tag] || 'group';
  };
  const selectorFor = (el) => {
    if (el.id) return '#' + CSS.escape(el.id);
    const parts = [];
    let node = el;
    while (node && node.nodeType === 1 && parts.length < 6) {
      let part = node.tagName.toLowerCase();
      const parent = node.parentElement;
      if (parent) {
        const siblings = Array.from(parent.children).filter((c) => c.tagName === node.tagName);
        if (siblings.length > 1) part += ':nth-of-type(' + (siblings.indexOf(node) + 1) + ')';
      }
      parts.unshift(part);
      if (node.id) { parts[0] = '#' + CSS.escape(node.id); break; }
      node = parent;
    }
    return parts.join(' > ');
  };
  const nameOf = (el) => {
    const label = el.getAttribute('aria-label') || el.getAttribute('placeholder') ||
      el.getAttribute('title') || el.getAttribute('alt') || '';
    if (label) return label.trim().slice(0, 80);
    if (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA') {
      const type = (el.getAttribute('type') || 'text').toLowerCase();
      if (['submit','button','reset'].includes(type)) return (el.value || type).trim().slice(0, 80);
      if (el.id) {
        const linked = document.querySelector('label[for="' + CSS.escape(el.id) + '"]');
        if (linked && linked.textContent) return linked.textContent.trim().slice(0, 80);
      }
      return '';
    }
    return (el.innerText || el.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 80);
  };
  const actionsOf = (role, el) => {
    const a = new Set();
    if (['button','link','listitem','checkbox','radio','tab','menuitem'].includes(role)) a.add('click');
    if (['edit','combobox','document'].includes(role)) { a.add('type'); a.add('focus'); }
    if (['list','document','group','datagrid'].includes(role)) a.add('scroll');
    if (el && el.tagName === 'SELECT') { a.add('select'); a.add('click'); }
    if (el && (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA') && el.disabled) a.clear();
    return Array.from(a);
  };
  const out = [];
  const walk = (el, depth) => {
    if (!el || out.length > 600 || depth > 12) return;
    const style = window.getComputedStyle(el);
    const rect = el.getBoundingClientRect();
    const visible = style.display !== 'none' && style.visibility !== 'hidden' &&
      parseFloat(style.opacity || '1') > 0.05 && rect.width > 0 && rect.height > 0;
    const role = roleOf(el);
    const name = nameOf(el);
    const actions = actionsOf(role, el);
    if (visible && (name || actions.length)) {
      out.push({
        selector: selectorFor(el),
        role: role,
        name: name,
        rect: [Math.round(rect.x), Math.round(rect.y), Math.round(rect.width), Math.round(rect.height)],
        enabled: !(el.disabled === true),
        actions: actions,
        value: (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA' || el.tagName === 'SELECT') ? String(el.value || '') : '',
        depth: depth,
        tag: el.tagName.toLowerCase()
      });
    }
    for (const child of el.children) walk(child, depth + 1);
  };
  // Start at the body's children: the body's own text is every word on the page,
  // which would be the noisiest possible entry in the vocabulary.
  for (const child of document.body.children) walk(child, 0);
  return JSON.stringify(out);
})()
"""


class Page:
    """One tab, driven synchronously. Every call is a request and its answer."""

    def __init__(self, ws_url: str, *, timeout: float = 10.0) -> None:
        try:
            from websockets.sync.client import connect
        except Exception as exc:  # pragma: no cover - the engine ships websockets
            raise BrowserUnavailable(f"no websocket client: {exc}") from exc
        self._ws = connect(ws_url, open_timeout=timeout, max_size=32 * 1024 * 1024)
        self._next_id = 0
        self._timeout = timeout
        self.events: list[dict[str, Any]] = []
        # Every command sent, so a test can assert how an action was carried out
        # (for instance: through Input events, never through a window activation).
        self.sent: list[str] = []

    def send(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        """Send one command and wait for its answer, keeping events aside."""
        self._next_id += 1
        message_id = self._next_id
        self.sent.append(method)
        self._ws.send(json.dumps({"id": message_id, "method": method, "params": params or {}}))
        while True:
            raw = self._ws.recv(timeout=self._timeout)
            message = json.loads(raw)
            if message.get("id") == message_id:
                if "error" in message:
                    raise CdpError(f"{method}: {message['error'].get('message')}")
                return dict(message.get("result") or {})
            self.events.append(message)

    # -- navigation --------------------------------------------------------

    def navigate(self, url: str) -> None:
        self.send("Page.enable")
        self.send("Page.navigate", {"url": url})
        # Wait for the load event, with a cap so a page that never finishes
        # does not hang the caller.
        deadline = time.monotonic() + self._timeout
        while time.monotonic() < deadline:
            try:
                raw = self._ws.recv(timeout=0.2)
            except TimeoutError:
                continue
            message = json.loads(raw)
            if message.get("method") == "Page.loadEventFired":
                return
            self.events.append(message)

    def evaluate(self, expression: str, *, cli_api: bool = False) -> Any:
        params: dict[str, Any] = {"expression": expression, "returnByValue": True, "awaitPromise": True}
        if cli_api:
            # getEventListeners lives in the DevTools command-line API.
            params["includeCommandLineAPI"] = True
        result = self.send("Runtime.evaluate", params)
        details = result.get("exceptionDetails")
        if details:
            text = (details.get("exception") or {}).get("description") or details.get("text") or "page error"
            raise CdpError(f"the page raised: {str(text).splitlines()[0]}")
        return (result.get("result") or {}).get("value")

    # -- the element tree --------------------------------------------------

    def elements(self) -> list[Element]:
        """The page as our element vocabulary: role, name, box, actions, selector."""
        payload = self.evaluate(_READ_DOM)
        if not payload:
            return []
        raw = json.loads(payload)
        elements: list[Element] = []
        for item in raw:
            rect = item.get("rect") or [0, 0, 0, 0]
            elements.append(
                Element(
                    eid=str(item.get("selector") or ""),
                    role=str(item.get("role") or "group"),
                    name=str(item.get("name") or ""),
                    rect=Rect(int(rect[0]), int(rect[1]), int(rect[2]), int(rect[3])),
                    enabled=bool(item.get("enabled", True)),
                    actions=frozenset(str(a) for a in item.get("actions") or []),
                    value=str(item.get("value") or ""),
                    depth=int(item.get("depth") or 0),
                )
            )
        return elements

    # -- acting ------------------------------------------------------------

    def box_of(self, selector: str) -> Rect | None:
        expression = (
            "(() => { const el = document.querySelector(%s); if (!el) return null;"
            " const r = el.getBoundingClientRect();"
            " return JSON.stringify([Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height)]); })()"
            % json.dumps(selector)
        )
        payload = self.evaluate(expression)
        if not payload:
            return None
        x, y, width, height = json.loads(payload)
        return Rect(int(x), int(y), int(width), int(height))

    # What "the click did something" means, measured rather than guessed. A
    # MutationObserver alone is not enough: toggling a checkbox or focusing a
    # field changes state without mutating the DOM.
    _WATCH = """
    (() => {
      window.__drishtiMutations = 0;
      if (window.__drishtiObserver) window.__drishtiObserver.disconnect();
      window.__drishtiObserver = new MutationObserver((list) => { window.__drishtiMutations += list.length; });
      window.__drishtiObserver.observe(document, {subtree: true, childList: true, attributes: true, characterData: true});
      const fields = Array.from(document.querySelectorAll('input,select,textarea'))
        .map((el) => [el.id || el.name || '', String(el.value || ''), el.checked === true]);
      return JSON.stringify({
        url: location.href,
        title: document.title,
        active: document.activeElement ? (document.activeElement.id || document.activeElement.tagName) : '',
        scroll: Math.round(window.scrollY),
        text: (document.body ? document.body.innerText.length : 0),
        fields: fields
      });
    })()
    """

    _POINTER_EVENTS = ("pointerdown", "mousedown", "pointerup", "mouseup", "contextmenu", "pointerover")

    def pointer_listeners(self, selector: str) -> list[str]:
        """The pointer-type listeners on an element or its ancestors, if any."""
        expression = (
            "(() => { const el = document.querySelector(%s); if (!el) return '[]';"
            " const names = new Set(); let node = el;"
            " while (node) { Object.keys(getEventListeners(node)).forEach((k) => names.add(k)); node = node.parentElement; }"
            " return JSON.stringify([...names]); })()" % json.dumps(selector)
        )
        try:
            return list(json.loads(self.evaluate(expression, cli_api=True) or "[]"))
        except Exception:
            return []

    def signature(self) -> str:
        """Page state before a click, so the change can be measured after it."""
        return str(self.evaluate(self._WATCH) or "")

    def dom_click(self, selector: str) -> bool:
        """Call the element's own click(), which is a real click to the page.

        No mouse event is sent, so the browser never activates its window and the
        user's keyboard stays where it was.
        """
        expression = (
            "(() => { const el = document.querySelector(%s); if (!el) return false; el.click(); return true; })()"
            % json.dumps(selector)
        )
        return bool(self.evaluate(expression))

    def click(self, selector: str, *, mode: str = "auto") -> dict[str, Any]:
        """Click an element, preferring the path that cannot steal focus.

        * `dom`   - the element's own click(); no mouse event, no activation.
        * `mouse` - a synthetic press and release at the element's centre; this is
                    what some elements need, and it makes Chrome activate.
        * `auto`  - dom first, and the mouse only when the page did not change.
        """
        if mode not in ("dom", "mouse", "auto"):
            raise CdpError(f"unknown click mode {mode!r}")
        if mode in ("dom", "auto"):
            before = self.signature() if mode == "auto" else ""
            clicked = self.dom_click(selector)
            if not clicked:
                raise CdpError(f"no element matches {selector!r}")
            mutations = int(self.evaluate("window.__drishtiMutations || 0") or 0)
            changed = True
            if mode == "auto":
                after = self.evaluate(
                    "JSON.stringify({url: location.href, title: document.title,"
                    " active: document.activeElement ? (document.activeElement.id || document.activeElement.tagName) : '',"
                    " scroll: Math.round(window.scrollY), text: (document.body ? document.body.innerText.length : 0),"
                    " fields: Array.from(document.querySelectorAll('input,select,textarea'))"
                    ".map((el) => [el.id || el.name || '', String(el.value || ''), el.checked === true])})"
                )
                changed = mutations > 0 or str(after) != before
            if mode == "dom" or changed:
                box = self.box_of(selector) or Rect(0, 0, 0, 0)
                return {"mode": "dom", "box": box, "mutations": mutations, "fell_back": False}
            # Nothing changed. Only then is the mouse worth its cost - and only
            # for an element that listens for pointer events the DOM click does
            # not produce. A click on something inert stays on the DOM path.
            listeners = self.pointer_listeners(selector)
            if not any(name in self._POINTER_EVENTS for name in listeners):
                box = self.box_of(selector) or Rect(0, 0, 0, 0)
                return {"mode": "dom", "box": box, "mutations": mutations, "fell_back": False, "inert": True}
        box = self.mouse_click(selector)
        return {"mode": "mouse", "box": box, "mutations": 0, "fell_back": mode == "auto"}

    def mouse_click(self, selector: str) -> Rect:
        """A synthetic press and release at the element's centre.

        Kept as an explicit fallback: it is the only way to reach elements that
        need real pointer events, and it makes the browser activate its window,
        which moves the user's keyboard into the browser for a moment.
        """
        box = self.box_of(selector)
        if box is None:
            raise CdpError(f"no element matches {selector!r}")
        if box.is_empty():
            raise CdpError(f"{selector!r} has no area to click")
        x, y = box.center
        self.send("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
        self.send("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y, "button": "left", "clickCount": 1})
        self.send("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x, "y": y, "button": "left", "clickCount": 1})
        return box

    def focus(self, selector: str) -> None:
        expression = (
            "(() => { const el = document.querySelector(%s); if (!el) return false; el.focus(); return true; })()"
            % json.dumps(selector)
        )
        if not self.evaluate(expression):
            raise CdpError(f"no element matches {selector!r}")

    def type_text(self, selector: str, text: str) -> None:
        """Focus the field and insert the text as the browser would."""
        self.focus(selector)
        self.send("Input.insertText", {"text": text})

    def value_of(self, selector: str) -> str:
        expression = (
            "(() => { const el = document.querySelector(%s); return el ? String(el.value || '') : null; })()"
            % json.dumps(selector)
        )
        return str(self.evaluate(expression) or "")

    def close(self) -> None:
        try:
            self._ws.close()
        except Exception:
            pass


# How long a fresh tab is given to finish loading before the caller reads it anyway.
# A page that never finishes is not a reason to hang: the caller's own wait, or its
# refusal, is the answer then.
LOAD_S = 10.0


def wait_loaded(page: Any, seconds: float = LOAD_S) -> bool:
    """Wait until the page says its document has finished loading.

    The tab is created with its address, and the browser answers with a WebSocket before
    the document is parsed. Reading straight away is how "the page has no cell box" came
    to mean "the page is not loaded yet" - the same fault three times in one night, in the
    Docs body, the Sheets cell box and the brain's listening line. One wait here covers
    every caller instead of each one guessing.
    """
    deadline = time.monotonic() + seconds
    while True:
        try:
            state = str(page.evaluate("document.readyState") or "")
        except Exception:
            state = ""
        if state == "complete":
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.05)


def wait_for_box(page: Any, selector: str, seconds: float = 5.0) -> Any:
    """The element's box, once the page has one; None only when it still has none.

    For a control a caller needs by name rather than a whole document: a page can have
    some of its controls and not others, and asking once answers "not there" for a
    control that is on its way. The box, not the element, because a caller that needs a
    box is about to click it.
    """
    deadline = time.monotonic() + seconds
    while True:
        box = page.box_of(selector)
        if box is not None or time.monotonic() >= deadline:
            return box
        time.sleep(0.05)


def open_page(url: str = "about:blank", *, chrome: Chrome | None = None, headless: bool = True) -> tuple[Chrome, Page]:
    """Launch (or reuse) a browser and open one page in it.

    Headless by default, because automation wants a browser nobody has to look
    at. `headless=False` is for showing a person what is happening.

    The page has finished loading by the time this returns, or the cap has passed: see
    `wait_loaded`.
    """
    browser = chrome or Chrome.launch(headless=headless)
    page = Page(browser.page_ws_url(url))
    wait_loaded(page)
    return browser, page


def available() -> bool:
    return find_browser() is not None
