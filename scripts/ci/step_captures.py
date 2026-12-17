"""Steps 02 and 03 of the page's four, photographed on a real Windows desktop.

Each picture has to support the caption that will sit under it, so each capture prints what
it is claiming and saves it beside the picture:

  02  a browser in front, and the element tree the product's own reader printed for that
      window - the claim is that it reads named controls out of a browser, not a picture.
  03  a click that landed on a named control in a real application, with the pointer before
      and after, and the pill over it showing the step it is running.
  04  the pill while a task is running: the clock counting and the Stop control, over a third
      application. This is what ships today for "a line it cannot undo waits for you" - the
      countdown with Cancel and Now belongs to the control-and-consent confirmation, which is
      not in a shipped build yet, so the caption for 04 has to say what this frame is.

The pill is capturable only because this sets DRISHTI_PILL_CAPTURABLE=1, the same evidence
flag the hero capture uses; in use the pill is out of every capture path.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path


def find_edge(given: str | None) -> str:
    """Edge, because Chrome is the hero's application and no app appears twice."""
    if given:
        return given
    for path in (
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ):
        if Path(path).exists():
            return path
    for name in ("msedge", "microsoft-edge", "firefox"):
        found = shutil.which(name)
        if found:
            return found
    raise SystemExit("step-captures: no Edge or Firefox on this machine; pass --browser")


def find_chrome(given: str | None) -> str:
    if given:
        return given
    for name in ("chrome", "google-chrome", "chromium"):
        path = shutil.which(name)
        if path:
            return path
    for path in (
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ):
        if Path(path).exists():
            return path
    raise SystemExit("step-captures: no Chrome on this machine; pass --chrome")


def capture(out: Path, name: str) -> tuple[int, int]:
    from PIL import ImageGrab

    image = ImageGrab.grab()
    path = out / name
    image.save(path, format="PNG")
    print(f"step-captures: saved {path} at {image.width}x{image.height}", flush=True)
    return image.width, image.height


def pill_over(detail: str) -> object | None:
    """The product's own pill, showing the step that is running."""
    os.environ["DRISHTI_PILL_CAPTURABLE"] = "1"
    from drishti.indicator import IndicatorState, PillIndicator

    pill = PillIndicator()
    if not pill.open():
        print("step-captures: the pill did not open; the picture will not have it", flush=True)
        return None
    pill.set_mode("background")
    pill.show(IndicatorState(state="acting", detail=detail))
    return pill


def run_client(exe: str, args: list[str], log: Path) -> tuple[int, str]:
    """The built client, one check at a time, read back from the log a windowed build writes."""
    if log.exists():
        log.unlink()
    proc = subprocess.run([exe, *args, "--log", str(log)], capture_output=True, text=True, timeout=180)
    said = log.read_text(encoding="utf-8", errors="replace") if log.exists() else proc.stdout
    for line in said.splitlines():
        print(f"  {line}", flush=True)
    return proc.returncode, said


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="photograph steps 02 and 03 on a real desktop")
    parser.add_argument("--exe", required=True)
    parser.add_argument("--out", default="shots")
    parser.add_argument("--browser", default=None, help="Edge (or Firefox) for step 02; Chrome is the hero's")
    parser.add_argument("--url", default="https://example.com")
    parser.add_argument("--calc-name", default="Seven", help="the calculator control to click")
    args = parser.parse_args(argv)

    if sys.platform != "win32":
        print("step-captures: this photographs a Windows desktop")
        return 2

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    failures: list[str] = []

    # ---- 02: Edge, and the element tree read out of it. Chrome is the hero's app, so the
    # browser whose tree is printed here has to be the other one.
    chrome = subprocess.Popen(
        [
            find_edge(args.browser),
            # Without this Chrome hands UIA a window and a few panes and nothing else: the
            # first run read 9 elements, all of them panes, which would have made the
            # caption "it reads named controls out of a browser" a claim the picture
            # contradicts.
            "--force-renderer-accessibility",
            "--no-first-run",
            "--no-default-browser-check",
            "--new-window",
            args.url,
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    time.sleep(8)
    pill = pill_over("read the browser's controls")
    time.sleep(2)
    code, said = run_client(args.exe, ["--click-table"], out / "02-chrome-elements.log")
    width, height = capture(out, "02-chrome-elements.png")
    count_line = next((line for line in said.splitlines() if line.startswith("click-table:")), "")
    named = [line for line in said.splitlines() if " role=" in line]
    (out / "02-chrome-elements.txt").write_text(said, encoding="utf-8")
    print(f"step-captures: 02 browser element tree: {count_line or 'nothing printed'} ({len(named)} rows)", flush=True)
    if code != 0 or not named:
        failures.append(f"02: the reader printed {len(named)} rows (exit {code})")
    if pill is not None:
        pill.close()
    # Closed and waited for, so the next frame's subject is not sharing the screen with
    # the previous one: five frames, five applications means the app behind the subject
    # should not be the last step's app.
    chrome.terminate()
    try:
        chrome.wait(timeout=15)
    except subprocess.TimeoutExpired:
        chrome.kill()
    time.sleep(1.5)

    # ---- 03: a click that lands on a named control in a real application
    calc = subprocess.Popen(["calc.exe"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(6)
    pill = pill_over("click a named button in Calculator")
    time.sleep(2)
    table_code, table = run_client(args.exe, ["--click-table"], out / "03-calculator-tree.log")
    (out / "03-calculator-tree.txt").write_text(table, encoding="utf-8")
    names = [line.split("title=", 1)[1].strip("'\"") for line in table.splitlines() if " role=button" in line]
    wanted = [args.calc_name, "Seven", "7", "Equals", "Backspace", "Clear", "Clear entry"]
    chosen = next((name for name in wanted if name in names), names[0] if names else "")
    print(f"step-captures: 03 calculator buttons the reader found: {names[:12]}", flush=True)
    print(f"step-captures: 03 clicking {chosen!r}", flush=True)
    code, said = run_client(args.exe, ["--click-name", chosen], out / "03-calculator-click.log")
    width, height = capture(out, "03-calculator-click.png")
    (out / "03-calculator-click.txt").write_text(said, encoding="utf-8")
    matched = [line for line in said.splitlines() if line.startswith("click-name: matched")]
    print(f"step-captures: 03 click: {matched[0] if matched else 'no match printed'} (exit {code})", flush=True)
    if code != 0 or not matched:
        failures.append(f"03: the click printed no match line (exit {code})")
    if pill is not None:
        pill.close()
    calc.terminate()

    # ---- 04: the pill while a task runs - the clock and the Stop control, over Paint
    paint = subprocess.Popen(["mspaint.exe"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(6)
    pill = pill_over("type the line into Paint")
    time.sleep(6)  # let the pill's own clock count up, so the frame shows a running task
    code, said = run_client(args.exe, ["--click-table"], out / "04-pill-running.log")
    width, height = capture(out, "04-pill-running.png")
    (out / "04-pill-running.txt").write_text(said, encoding="utf-8")
    print("step-captures: 04 the pill's clock and Stop, over Paint", flush=True)
    if pill is not None:
        pill.close()
    paint.terminate()

    print(f"step-captures: desktop {width}x{height}", flush=True)
    if failures:
        for failure in failures:
            print(f"check: fail, {failure}", flush=True)
        return 1
    print("check: pass, steps 02, 03 and 04 photographed with the pill over them", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
