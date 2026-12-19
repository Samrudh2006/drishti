"""Driving a page the way a person with only a keyboard does.

Two measurements are built on this module: whether every control on a page can be
reached and operated with no pointer (`test_keyboard_reach.py`), and whether the
order focus moves in is the order the page reads in (`test_focus_order.py`). Both
walk the page with real Tab key events through the browser's own input pipeline,
and both name the control that broke them rather than only counting.

Three things are held down here, because a measurement that cannot fail is not one:

* **A control is every control that is on the screen.** The list is taken from the
  document, filtered only for disabled and invisible, and *not* filtered by
  `tabIndex`. A control taken out of the tab order is the failure these tests exist
  to see, so it has to appear in the list of things that must be reachable rather
  than quietly leave it.
* **Activation is recorded, not assumed.** A capture-phase listener records the
  click the browser fires and stops it before the page's own handler runs, so the
  walk learns that a control *is* keyboard-activatable without starting a model
  download, opening a practice or following a link. `detail` on that click is 0
  for a keyboard activation and 1 or more for a pointer one, which is how the tests
  tell the two apart.
* **No pointer event is dispatched anywhere.** The walk only ever sends key events,
  and it asserts that the page saw no `pointerdown` or `mousedown` at all.

The label of a control is its id when it has one, and otherwise its tag and the
first words of its text, so a failure names something a person can find on the page.

The guarantee the two measurements assert: **every control on screen is reachable by
keyboard, and every control that is not on screen is reachable after opening the
disclosure that holds it.** A control inside a closed `<details>` is not on screen, so
it is not counted; the `<summary>` that opens the disclosure is on screen, and it is
counted and must be reachable. `open_disclosures` puts the page in the state a person
reaches by opening each one, so the controls behind them are measured too.
"""

from __future__ import annotations

import time
from typing import Any

# The elements a person can operate. `[tabindex]` is included so a div pretending
# to be a control is measured too, and `a[href]` rather than every `a`, because a
# link with no href is not focusable and is not a control.
CONTROLS_JS = """(() => {
  const labelOf = (el) => {
    if (!el || !el.tagName) return 'body';
    if (el.tagName.toLowerCase() === 'body' || el.tagName.toLowerCase() === 'html') return 'body';
    const id = el.id ? el.id : '';
    if (id) return id;
    const text = (el.textContent || '').trim().replace(/\\s+/g, ' ').slice(0, 24);
    return el.tagName.toLowerCase() + ':' + text;
  };
  const sel = 'a[href], button, input, textarea, select, summary, [tabindex]';
  // A control inside a closed <details> is not on the screen: the browser hides it,
  // keeps it out of the tab order and does not expose it to assistive technology. The
  // <summary> that opens it is on the screen, is focusable, and is counted here.
  const onScreen = (el) => !el.closest('details:not([open])');
  return [...document.querySelectorAll(sel)]
    .filter((el) => onScreen(el) && !el.disabled && el.getClientRects().length > 0
      && getComputedStyle(el).visibility !== 'hidden')
    .map((el) => {
      const r = el.getBoundingClientRect();
      return {
        label: labelOf(el),
        tag: el.tagName.toLowerCase(),
        type: (el.type || '').toLowerCase(),
        top: Math.round(r.top),
        left: Math.round(r.left),
        width: Math.round(r.width),
        height: Math.round(r.height),
        tab_index: el.tabIndex,
      };
    });
})()"""

ACTIVE_JS = """(() => {
  const el = document.activeElement;
  if (!el || !el.tagName) return 'body';
  const tag = el.tagName.toLowerCase();
  if (tag === 'body' || tag === 'html') return 'body';
  if (el.id) return el.id;
  const text = (el.textContent || '').trim().replace(/\\s+/g, ' ').slice(0, 24);
  return tag + ':' + text;
})()"""

VALUE_JS = """(() => {
  const el = document.activeElement;
  return el && 'value' in el ? String(el.value) : null;
})()"""

# The recorder. Capture phase, and it stops the event before the page's own
# handler sees it: the walk proves a control can be activated without running what
# the activation would do. `pointers` counts anything that came from a pointer, and
# it has to stay at zero for the whole walk.
INSTALL_RECORDER = """(() => {
  const labelOf = (el) => {
    if (!el || !el.tagName) return 'body';
    const id = el.id ? el.id : '';
    if (id) return id;
    const text = (el.textContent || '').trim().replace(/\\s+/g, ' ').slice(0, 24);
    return el.tagName.toLowerCase() + ':' + text;
  };
  window.__keys = { clicks: [], pointers: 0 };
  for (const name of ['pointerdown', 'mousedown']) {
    window.addEventListener(name, () => { window.__keys.pointers += 1; }, true);
  }
  window.addEventListener('click', (event) => {
    const el = event.target.closest ? event.target.closest('a[href], button, input, textarea, select, summary, [tabindex]') : event.target;
    window.__keys.clicks.push({ label: labelOf(el), detail: event.detail });
    event.preventDefault();
    event.stopPropagation();
  }, true);
  return true;
})()"""

RECORDED_JS = "window.__keys"

# The three keys a keyboard-only walk needs: the name the DOM reports, the code
# the browser uses for the physical key, and the virtual key code Chrome needs to
# treat the event as a real key rather than as text.
_KEYS: dict[str, tuple[str, str, int, str]] = {
    "Tab": ("Tab", "Tab", 9, ""),
    "Enter": ("Enter", "Enter", 13, "\r"),
    "Space": (" ", "Space", 32, " "),
}


def press(page: Any, name: str) -> None:
    """One real key event, down and up, through the browser's own input pipeline."""
    key, code, virtual, text = _KEYS[name]
    for kind in ("keyDown", "keyUp"):
        params: dict[str, Any] = {
            "type": kind,
            "key": key,
            "code": code,
            "windowsVirtualKeyCode": virtual,
            "nativeVirtualKeyCode": virtual,
        }
        # Enter and Space only perform their default action - activating a button,
        # toggling a checkbox - when the event carries the character it types. A
        # keyDown with no text moves nothing, which is how a walk can look like it
        # pressed Enter and measure nothing at all.
        if text and kind == "keyDown":
            params["text"] = text
            params["unmodifiedText"] = text
        page.send("Input.dispatchKeyEvent", params)


def settle(page: Any, *, seconds: float = 10.0) -> list[dict[str, Any]]:
    """The controls once the page has finished drawing them.

    Both pages build part of themselves from a state they fetch after the document
    loads, so the list a test reads the instant after navigate is shorter than the
    list a person meets: the practice page draws three sentence chips from that
    fetch. So the wait is for the document to be complete and for both the control
    list and the number of resources the page has fetched to stop changing, not for
    the list to be non-empty - a page that has drawn four of its seven controls has
    stopped changing for a moment too.
    """
    deadline = time.monotonic() + seconds
    previous: tuple[list[str], int] | None = None
    stable_since = time.monotonic()
    while time.monotonic() < deadline:
        if page.evaluate("document.readyState") != "complete":
            time.sleep(0.05)
            continue
        found = controls(page)
        fetched = page.evaluate("performance.getEntriesByType('resource').length")
        seen = ([row["label"] for row in found], int(fetched or 0))
        if seen != previous:
            previous = seen
            stable_since = time.monotonic()
        elif time.monotonic() - stable_since > 0.5:
            return found
        time.sleep(0.05)
    return controls(page)


def controls(page: Any) -> list[dict[str, Any]]:
    """Every visible, enabled control on the page, in document order."""
    found: list[dict[str, Any]] = page.evaluate(CONTROLS_JS)
    return found


def record(page: Any) -> None:
    """Install the click and pointer recorder, replacing any earlier one."""
    page.evaluate(INSTALL_RECORDER)


def recorded(page: Any) -> dict[str, Any]:
    value: dict[str, Any] = page.evaluate(RECORDED_JS)
    return value


def tab_order(page: Any, presses: int) -> list[str]:
    """The labels focus lands on, in order, one per Tab. Stops at the wrap to body."""
    order: list[str] = []
    for _ in range(presses):
        press(page, "Tab")
        label = page.evaluate(ACTIVE_JS)
        if label == "body":
            break
        order.append(label)
    return order


def open_disclosures(page: Any) -> list[str]:
    """Open every closed <details>, and leave focus where it was.

    The contents of a disclosure are not on the screen until it is opened, and the
    guarantee is about what is on the screen. This puts the page in the state a person
    reaches by opening each one, without moving focus: the walk has to start at the top
    of the page, and a browser remembers the last focused element rather than resetting
    when focus is dropped. The <summary> itself stays a control, and the walk tabs to it
    and activates it like any other.
    """
    opened: list[Any] = page.evaluate(
        """(() => {
          const out = [];
          for (const d of document.querySelectorAll('details:not([open])')) {
            d.open = true;
            const s = d.querySelector('summary');
            out.push(((s && s.textContent) || '').trim().replace(/\\s+/g, ' ').slice(0, 24));
          }
          return out;
        })()"""
    )
    time.sleep(0.05)
    return [str(label) for label in opened]


def visual_order(found: list[dict[str, Any]]) -> list[str]:
    """The order the page reads in: top to bottom, and left to right within a row."""
    return [row["label"] for row in sorted(found, key=lambda row: (row["top"], row["left"]))]


def _operate(page: Any, control: dict[str, Any]) -> dict[str, Any]:
    """Operate one focused control with the key its own kind is operated with.

    A button or a link takes Enter, a checkbox takes Space, and a text field takes
    the characters a person would type. Each returns what happened, so the caller
    can say which control failed and how.
    """
    tag, kind = control["tag"], control["type"]
    if tag in ("input", "textarea") and kind in ("", "text", "password", "search", "email", "number"):
        before = page.evaluate(VALUE_JS)
        page.send("Input.insertText", {"text": "a"})
        after = page.evaluate(VALUE_JS)
        return {"how": "typed", "worked": before != after, "before": before, "after": after}
    key = "Space" if kind in ("checkbox", "radio") else "Enter"
    press(page, key)
    return {"how": key, "worked": None}


def reach(page: Any) -> dict[str, Any]:
    """Reach and operate every control with the keyboard, and say what did not work.

    One pass: each Tab is followed by the operation for whatever control it landed
    on, and the click the browser fires for a keyboard activation is the proof that
    the control is operable that way. `detail` is 0 for a key and 1 or more for a
    pointer, which is how a keyboard activation is told from a click.
    """
    record(page)
    found = settle(page)
    by_label = {row["label"]: row for row in found}
    visited: list[str] = []
    unoperated: list[dict[str, Any]] = []

    for _ in range(len(found) + 2):
        press(page, "Tab")
        label = page.evaluate(ACTIVE_JS)
        if label == "body":
            break
        if label in visited:
            continue
        visited.append(label)
        control = by_label.get(label)
        if control is None:
            continue
        result = _operate(page, control)
        if result["how"] == "typed":
            worked = bool(result["worked"])
            why = f"typing into it left the value at {result['before']!r}"
        else:
            clicks = [click for click in recorded(page)["clicks"] if click["label"] == label]
            worked = any(click["detail"] == 0 for click in clicks)
            why = f"{result['how']} fired no keyboard click"
        if not worked:
            unoperated.append({"label": label, "how": result["how"], "why": why})

    unreachable = [label for label in by_label if label not in visited]
    repeated = sorted({label for label in visited if visited.count(label) > 1})
    return {
        "controls": [row["label"] for row in found],
        "visited": visited,
        "unreachable": unreachable,
        "unoperated": unoperated,
        "repeated": repeated,
        "pointers": recorded(page)["pointers"],
    }


def describe(result: dict[str, Any], where: str) -> str:
    """One sentence naming what failed, for a test's own message."""
    parts = []
    if result["unreachable"]:
        parts.append("Tab never reached " + ", ".join(sorted(result["unreachable"])))
    for bad in result["unoperated"]:
        parts.append(f"{bad['label']} ({bad['how']}): {bad['why']}")
    if result["pointers"]:
        parts.append(f"{result['pointers']} pointer events reached the page")
    if not parts:
        return f"{where}: every one of {len(result['controls'])} controls was reached and operated by keyboard"
    return f"{where}: " + "; ".join(parts)
