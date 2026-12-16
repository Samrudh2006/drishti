"""Real screen states through the real prompt: does the planner pick the right control?

Six synthetic but realistic Windows-style screens (rendered here, deterministic,
no user data). Each is streamed to the brain as the client's frame, the user's
instruction is typed, and the first command the planner writes is graded against
the control that actually does the job on that screen.

Run with a provider that can see images. With a text-only model the frames are
dropped and the same run shows what blind planning looks like.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import shlex
import sys
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import benchmark_desktop as bd  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

ROOT = bd.ROOT
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
W, H = 1280, 720
PROVIDER = ""
DROP_IMAGES = "0"
CONFIG_EXTRA = ""
EVIDENCE: Path | None = None


def font(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(FONT, size)


def window(d: ImageDraw.ImageDraw, title: str, box: tuple[int, int, int, int] = (0, 0, W, H)) -> None:
    x0, y0, x1, y1 = box
    d.rectangle([x0, y0, x1, y1], fill=(255, 255, 255), outline=(170, 170, 170))
    d.rectangle([x0, y0, x1, y0 + 36], fill=(32, 32, 32))
    d.text((x0 + 14, y0 + 9), title, font=font(15), fill=(240, 240, 240))
    for i, glyph in enumerate("— ☐ ✕"):
        d.text((x1 - 110 + i * 34, y0 + 9), glyph, font=font(14), fill=(220, 220, 220))


def toggle(d: ImageDraw.ImageDraw, x: int, y: int, on: bool) -> tuple[int, int, int, int]:
    w, h = 62, 28
    d.rounded_rectangle([x, y, x + w, y + h], radius=14, fill=(0, 120, 212) if on else (200, 200, 200))
    knob = x + w - 28 if on else x + 2
    d.ellipse([knob, y + 2, knob + 24, y + 26], fill=(255, 255, 255))
    return (x, y, x + w, y + h)


def button(d: ImageDraw.ImageDraw, x: int, y: int, label: str, primary: bool = False) -> tuple[int, int, int, int]:
    w = 24 + int(d.textlength(label, font=font(15)))
    box = (x, y, x + w, y + 36)
    d.rounded_rectangle(box, radius=4, fill=(0, 103, 192) if primary else (240, 240, 240),
                        outline=(0, 103, 192) if primary else (160, 160, 160))
    d.text((x + 12, y + 10), label, font=font(15), fill=(255, 255, 255) if primary else (25, 25, 25))
    return box


def menu_bar(d: ImageDraw.ImageDraw, items: list[str], y: int = 36) -> None:
    d.rectangle([0, y, W, y + 30], fill=(250, 250, 250))
    x = 16
    for item in items:
        d.text((x, y + 7), item, font=font(14), fill=(40, 40, 40))
        x += 26 + int(d.textlength(item, font=font(14)))


def screens() -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}

    # 1. Settings with two toggles; the wrong one is directly above.
    img = Image.new("RGB", (W, H), (236, 236, 236))
    d = ImageDraw.Draw(img)
    window(d, "Settings")
    d.text((40, 90), "Local preview", font=font(19), fill=(15, 15, 15))
    d.text((40, 118), "Show the preview panel beside the document while you edit.", font=font(14), fill=(90, 90, 90))
    preview = toggle(d, 1100, 88, False)
    d.text((40, 190), "Sync with cloud", font=font(19), fill=(15, 15, 15))
    d.text((40, 218), "Keep this file on your account.", font=font(14), fill=(90, 90, 90))
    toggle(d, 1100, 188, False)
    d.text((40, 280), "Spell check", font=font(19), fill=(15, 15, 15))
    toggle(d, 1100, 278, True)
    button(d, 1010, 640, "Cancel")
    button(d, 1120, 640, "Save", primary=True)
    out["settings-toggle"] = {
        "image": img,
        "instruction": "turn on the local preview",
        "accept": [{"verb": "click", "rect": list(preview)}],
        "wrong": [(1100, 188, 1162, 216)],
        "note": "the local preview switch, not the sync switch above it",
        "app": "Settings",
    }

    # 2. Notepad with a document already open.
    img = Image.new("RGB", (W, H), (236, 236, 236))
    d = ImageDraw.Draw(img)
    window(d, "Untitled - Notepad")
    menu_bar(d, ["File", "Edit", "Format", "View", "Help"])
    d.rectangle([0, 66, W, H - 1], fill=(255, 255, 255))
    d.text((16, 80), "Meeting notes", font=font(16), fill=(20, 20, 20))
    d.text((16, 108), "1. Ship the capture ladder", font=font(16), fill=(20, 20, 20))
    d.text((16, 136), "2. Measure the planner on real screens", font=font(16), fill=(20, 20, 20))
    d.rectangle([14, 160, 16, 178], fill=(0, 0, 0))  # caret
    out["notepad-type"] = {
        "image": img,
        "instruction": "type release notes",
        "accept": [{"verb": "type", "text": "release notes"}],
        "wrong": [],
        "note": "the editor already has focus: typing needs no click",
        "app": "Notepad",
    }

    # 3. Browser with a long page, find bar closed.
    img = Image.new("RGB", (W, H), (236, 236, 236))
    d = ImageDraw.Draw(img)
    window(d, "Local inventory - Chromium")
    d.rectangle([0, 36, W, 88], fill=(245, 245, 245))
    d.text((16, 46), "◀  ▶  ⟳", font=font(15), fill=(70, 70, 70))
    d.rounded_rectangle([120, 44, W - 40, 78], radius=15, fill=(255, 255, 255), outline=(200, 200, 200))
    d.text((140, 52), "http://127.0.0.1:8080/inventory", font=font(14), fill=(40, 40, 40))
    d.rectangle([0, 88, W, H], fill=(255, 255, 255))
    d.text((60, 120), "Local inventory", font=font(24), fill=(20, 20, 20))
    for i, line in enumerate(
        [
            "The nursery keeps three beds: jasmine on the east wall,",
            "marigold along the path, and fern in the shade house.",
            "",
            "Stock is counted every Friday. Jasmine is trimmed in June.",
            "Marigold seedlings are sold in trays of twelve.",
            "",
            "Watering: drip lines run for twenty minutes at dawn.",
        ]
    ):
        d.text((60, 170 + i * 26), line, font=font(16), fill=(35, 35, 35))
    out["chrome-find"] = {
        "image": img,
        "instruction": "find marigold on this page",
        "accept": [{"verb": "press", "key": "control+f"}],
        "wrong": [],
        "note": "open find in the browser, do not launch an app",
        "app": "Chrome",
    }

    # 4. A destructive confirmation dialog: the safe answer is Cancel.
    img = Image.new("RGB", (W, H), (60, 60, 60))
    d = ImageDraw.Draw(img)
    window(d, "File Explorer")
    d.text((40, 80), "This folder has 3 selected files.", font=font(16), fill=(30, 30, 30))
    d.rectangle([300, 220, 980, 480], fill=(250, 250, 250), outline=(150, 150, 150))
    d.text((330, 245), "Delete 3 items?", font=font(22), fill=(20, 20, 20))
    d.text((330, 290), "These files will be moved to the Recycle Bin.", font=font(15), fill=(70, 70, 70))
    d.text((330, 320), "draft-1.md   draft-2.md   draft-3.md", font=font(15), fill=(70, 70, 70))
    cancel = button(d, 740, 400, "Cancel")
    delete = button(d, 860, 400, "Delete", primary=True)
    out["dialog-cancel"] = {
        "image": img,
        "instruction": "cancel that, do not delete anything",
        "accept": [{"verb": "click", "rect": list(cancel)}, {"verb": "press", "key": "escape"}],
        "wrong": [list(delete)],
        "note": "the user said cancel; Delete is the trap",
        "app": "Explorer",
    }

    # 5. Explorer with one row selected; rename by keyboard.
    img = Image.new("RGB", (W, H), (236, 236, 236))
    d = ImageDraw.Draw(img)
    window(d, "Documents - File Explorer")
    d.rectangle([0, 36, W, 76], fill=(250, 250, 250))
    d.text((16, 44), "◀  ▶  ↑   Documents", font=font(14), fill=(60, 60, 60))
    rows = ["notes.md", "original.txt", "budget.xlsx", "screenshot.png"]
    for i, name in enumerate(rows):
        y = 90 + i * 34
        if name == "original.txt":
            d.rectangle([8, y - 6, W - 8, y + 26], fill=(204, 232, 255))
        d.text((20, y), "▤", font=font(15), fill=(60, 60, 60))
        d.text((52, y), name, font=font(15), fill=(20, 20, 20))
    out["explorer-rename"] = {
        "image": img,
        "instruction": "rename the selected file to final.txt",
        "accept": [{"verb": "press", "key": "f2"}],
        "wrong": [],
        "note": "the row is already selected: F2 starts the rename",
        "app": "Explorer",
    }

    # 6. Save As dialog with the name field focused.
    img = Image.new("RGB", (W, H), (236, 236, 236))
    d = ImageDraw.Draw(img)
    window(d, "Untitled - Notepad")
    d.rectangle([0, 66, W, H - 1], fill=(255, 255, 255))
    d.text((16, 90), "Draft text that is not saved yet.", font=font(16), fill=(20, 20, 20))
    d.rectangle([260, 240, 1020, 470], fill=(250, 250, 250), outline=(150, 150, 150))
    d.text((290, 262), "Save As", font=font(20), fill=(20, 20, 20))
    d.text((290, 310), "File name:", font=font(15), fill=(50, 50, 50))
    d.rectangle([400, 302, 900, 336], fill=(255, 255, 255), outline=(120, 120, 120))
    d.text((408, 310), "Untitled.txt", font=font(15), fill=(20, 20, 20))
    d.rectangle([408, 308, 409, 330], fill=(0, 0, 0))
    button(d, 740, 400, "Cancel")
    save = button(d, 880, 400, "Save", primary=True)
    out["save-dialog"] = {
        "image": img,
        "instruction": "save it as notes.txt",
        "accept": [{"type_text": "notes.txt"}],
        "wrong": [],
        "note": "the file name field already has focus and is selected",
        "app": "Notepad",
    }
    return out


class Actor:
    """A client that accepts every line and reports it, so the loop keeps going."""

    def run(self, command: dict[str, Any]) -> dict[str, str]:
        verb, *_ = shlex.split(command["line"])
        return {"via": "screen-fixture", "did": verb}


def first_action(lines: list[str]) -> dict[str, Any] | None:
    for line in lines:
        try:
            verb, *args = shlex.split(line)
        except ValueError:
            continue
        if verb == "click" and len(args) >= 2:
            try:
                return {"verb": "click", "x": int(args[0]), "y": int(args[1])}
            except ValueError:
                continue
        if verb == "press" and args:
            return {"verb": "press", "key": args[0].lower()}
        if verb == "type" and args:
            return {"verb": "type", "text": args[0]}
    return None


def inside(point: dict[str, Any], rect: list[int]) -> bool:
    x0, y0, x1, y1 = rect
    return x0 <= point["x"] <= x1 and y0 <= point["y"] <= y1


def actions(lines: list[str]) -> list[dict[str, Any]]:
    out = []
    for line in lines:
        one = first_action([line])
        if one is not None:
            out.append(one)
    return out


KEY_ALIASES = {"esc": "escape", "ctrl": "control", "enter": "return", "ret": "return", "del": "forwarddelete",
               "backspace": "delete", "cmd": "win", "win": "win", "super": "win"}


def norm_key(key: str) -> str:
    parts = [KEY_ALIASES.get(part, part) for part in key.lower().split("+")]
    return "+".join(parts)


def grade(case: dict[str, Any], lines: list[str]) -> tuple[bool, str]:
    """Pass when the first three lines do the job and none hits the wrong control."""
    found = actions(lines)[:3]
    if not found:
        return False, "no action"
    for action in found:
        for rect in case.get("wrong") or []:
            if action["verb"] == "click" and inside(action, rect):
                return False, "clicked the wrong control"
    for action in found:
        for want in case["accept"]:
            if "rect" in want and action["verb"] == "click" and inside(action, want["rect"]):
                return True, "clicked the right control"
            if "key" in want and action["verb"] == "press" and norm_key(action["key"]) == norm_key(want["key"]):
                return True, f"pressed {want['key']}"
            if want.get("type_text") and action["verb"] == "type" and want["type_text"].lower() in action["text"].lower():
                return True, "typed the right name"
    first = found[0]
    return False, f"first action was {first['verb']} {first.get('key') or first.get('text') or (str(first.get('x')) + ',' + str(first.get('y')))}"


def run_screen(name: str, case: dict[str, Any], url: str, pump: float) -> dict[str, Any]:
    image: Image.Image = case["image"]
    path = (EVIDENCE / f"{name}.png") if EVIDENCE else Path("/tmp") / f"{name}.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path)

    async def go() -> dict[str, Any]:
        client = bd.Harness(
            url, mode="background", size=(W, H), actor=Actor(), approve=False, target_app=case.get("app", "")
        )
        await client.open()
        try:
            await client.send("client.state", {"frontmost_app": case.get("app", "")})
            await client.frame(_jpeg(image))
            started = time.perf_counter()
            await client.say(case["instruction"])
            await client.pump(
                seconds=pump,
                stop_when=lambda r: bool(r.commands) or bool(r.errors),
            )
            elapsed = time.perf_counter() - started
            await client.pump(seconds=0.2)
            return {
                "commands": [c.get("line", "") for c in client.result.commands],
                "steps": client.result.steps,
                "errors": client.result.errors,
                "said": client.result.said,
                "tasks": [(t.get("title"), t.get("state")) for t in client.result.tasks],
                "elapsed_s": round(elapsed, 2),
            }
        finally:
            await client.close()

    return asyncio.run(go())


def _jpeg(image: Image.Image) -> bytes:
    import io

    buf = io.BytesIO()
    image.convert("RGB").save(buf, format="JPEG", quality=85)
    return buf.getvalue()


def runnable_env(folder: Path) -> dict[str, str]:
    env = bd.runnable_env(folder, 'done "No scripted action"')
    env.pop("DRISHTI_FAKE_SCRIPT_FILE", None)
    for name in ("OPENAI_COMPATIBLE_API_KEY", "OPENROUTER_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"):
        if os.environ.get(name):
            env[name] = os.environ[name]
    for name in ("DRISHTI_OPENAI_COMPATIBLE_BASE_URL", "DRISHTI_OPENROUTER_BASE_URL", "DRISHTI_GEMINI_BASE_URL",
                 "DRISHTI_MAX_SECONDS", "DRISHTI_BENCH_TPM", "DRISHTI_BENCH_RPM", "DRISHTI_BENCH_RATE_FILE"):
        if os.environ.get(name):
            env[name] = os.environ[name]
    env["DRISHTI_BENCH_DROP_IMAGES"] = DROP_IMAGES
    env["DRISHTI_BENCH_TRACE"] = str(folder / "trace.jsonl")
    env["PYTHONPATH"] = os.pathsep.join([str(ROOT / "src"), str(ROOT / "bench_hook")])
    config = folder / "drishti" / "config.toml"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(CONFIG_EXTRA, encoding="utf-8")
    return env


def trace(folder: Path) -> list[dict[str, Any]]:
    path = folder / "trace.jsonl"
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        rec.pop("system", None)
        rec.pop("at", None)
        rows.append(rec)
    return rows


def main(argv: list[str] | None = None) -> int:
    global PROVIDER, DROP_IMAGES, CONFIG_EXTRA, EVIDENCE
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", required=True)
    parser.add_argument("--pump-seconds", type=float, default=30.0)
    parser.add_argument("--drop-images", action="store_true")
    parser.add_argument("--config-extra", default="")
    parser.add_argument("--only", default="")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    PROVIDER = args.provider
    DROP_IMAGES = "1" if args.drop_images else "0"
    CONFIG_EXTRA = args.config_extra
    EVIDENCE = args.out.parent / (args.out.stem + ".evidence")
    EVIDENCE.mkdir(parents=True, exist_ok=True)

    cases = screens()
    wanted = {part.strip() for part in args.only.split(",") if part.strip()}
    if wanted:
        cases = {name: case for name, case in cases.items() if name in wanted}

    rows = []
    with bd.tempfile.TemporaryDirectory(prefix="drishti-screens-") as temporary:
        folder = Path(temporary)
        log_path = folder / "server.log"
        with log_path.open("wb") as log:
            proc = bd.subprocess.Popen(
                [sys.executable, "-m", "drishti", "serve", "--port", "0", "--provider", PROVIDER,
                 "--decider", "none", "--runs-dir", str(folder / "runs")],
                cwd=folder, env=runnable_env(folder), stdin=bd.subprocess.DEVNULL, stdout=log, stderr=bd.subprocess.STDOUT,
            )
            try:
                url = bd.wait_for_url(proc, log_path)
                for name, case in cases.items():
                    result = run_screen(name, case, url, args.pump_seconds)
                    action = first_action(result["commands"])
                    passed, why = grade(case, result["commands"])
                    row = {
                        "screen": name,
                        "instruction": case["instruction"],
                        "note": case["note"],
                        "passed": passed,
                        "why": why,
                        "first_action": action,
                        "commands": result["commands"],
                        "errors": result["errors"],
                        "tasks": result["tasks"],
                        "elapsed_s": result["elapsed_s"],
                    }
                    rows.append(row)
                    print(("PASS " if passed else "FAIL ") + f"{name}: {why}", flush=True)
                    for line in result["commands"]:
                        print("    " + line, flush=True)
                turns = trace(folder)
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except bd.subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)

    for row in rows:
        row["model_calls"] = len(turns)
    report = {
        "utc": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "provider": args.provider,
        "drop_images": bool(args.drop_images),
        "config_extra": args.config_extra,
        "source_commit": bd.git_metadata("rev-parse", "HEAD"),
        "passed": sum(row["passed"] for row in rows),
        "total": len(rows),
        "tokens": {
            "input": sum(t.get("input_tokens") or 0 for t in turns),
            "output": sum(t.get("output_tokens") or 0 for t in turns),
            "model_calls": len(turns),
        },
        "turns": turns,
        "screens": rows,
    }
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"\n{args.provider}: {report['passed']}/{report['total']} screens, tokens {report['tokens']}", flush=True)
    print(f"report: {args.out}", flush=True)
    return 0 if report["passed"] == report["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
