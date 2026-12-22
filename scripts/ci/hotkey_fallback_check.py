"""The way in when Windows refuses the keyboard hook, proved on a real desktop.

No hosted runner refuses `SetWindowsHookExW`, so the refusal is forced with
`DRISHTI_FORCE_HOOK_REFUSED=1` - a flag that makes the hook path return the refusal without
calling it. Everything after that refusal is real: `RegisterHotKey` on this machine's
Windows, a `WM_HOTKEY` produced by really injected keys, a real release poll, and the
combination given back at the end.

That is the whole point. Machinery that has never fired is machinery that gets debugged at
the worst moment, and here the worst moment is a person's first evening with the product.

Exit 0 only when every check passed. Each line is printed as `check: pass, ...` or
`check: fail, ...` so a reader can see which one it was.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path
from typing import Any


def _press(backend: Any, keys: list[str], down: bool) -> None:
    from drishti.act.events import OSEvent

    order = keys if down else list(reversed(keys))
    for key in order:
        backend.post(OSEvent(kind="key_down" if down else "key_up", key=key))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", default="", help="write the same lines here")
    args = parser.parse_args(argv)

    lines: list[str] = []
    failures = [0]

    def check(ok: bool, what: str) -> None:
        lines.append(f"check: {'pass' if ok else 'fail'}, {what}")
        if not ok:
            failures[0] += 1

    if sys.platform != "win32":
        print("check: fail, this proves a Windows path and this is not Windows")
        return 1

    os.environ["DRISHTI_FORCE_HOOK_REFUSED"] = "1"

    from drishti.act.backend import live_backend
    from drishti.client.hotkey import HotkeyHook, make_hotkey

    said: list[str] = []
    state = make_hotkey(lambda: said.append("start"), lambda: said.append("end"))
    hook = HotkeyHook(state)
    started = hook.start()
    try:
        check(
            bool(started) and hook.route == "registerhotkey",
            f"the hook was refused and the chord registered with Windows instead "
            f"(installed={hook.installed}, route={hook.route!r}, error={hook.error!r})",
        )
        check("keyboard hook" in hook.error, f"the reason the hook was refused is kept: {hook.error!r}")

        desk = live_backend()
        keys = _key_names(state.hotkey)
        _press(desk, keys, down=True)
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline and "start" not in said:
            time.sleep(0.02)
        check("start" in said, f"a real press of {keys} opened the microphone")

        _press(desk, keys, down=False)
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline and "end" not in said:
            time.sleep(0.02)
        check("end" in said, "letting the keys go closed it again")
        check(said == ["start", "end"], f"the microphone opened once and closed once: {said}")
    finally:
        hook.stop()
    check(not hook.registered, "the combination is given back when the client stops")

    text = "\n".join(lines)
    print(text, flush=True)
    if args.report:
        Path(args.report).write_text(text + "\n", encoding="utf-8")
    return 0 if failures[0] == 0 else 1


def _key_names(preset: object) -> list[str]:
    """The keys to inject for a preset, in the shared grammar the backend understands."""
    from drishti.client.hotkey import VK_CONTROL, VK_MENU, VK_SPACE

    names = {VK_CONTROL: "control", VK_MENU: "option", VK_SPACE: "space"}
    return [names[key] for key in getattr(preset, "keys", ()) if key in names]


if __name__ == "__main__":
    raise SystemExit(main())
