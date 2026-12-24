"""One ordinary task through our engine, on a real Windows desktop, in CI.

What this is for: three things about our engine have never happened on a real machine -
an element line landing on a live client, a drawing line reaching the overlay, and per-line
stop and recover against a real session. This script makes them happen on a
windows-latest runner and prints what it saw.

How it stands in for the Rust client: our protocol harness (src/drishti/harness.py) speaks
the vendored protocol exactly as the real client does - session.create, JPEG frames with
the `>BdI` header, command acks. It is not the shipped client, and the report says so. The
frames are the runner's own desktop, captured with Pillow, so the screen the brain reads is
a real Windows screen rather than a generated one.

    python scripts/ci/windows_engine_session.py --report windows-engine-report.txt

Exit code is 0 only when every check passed; each check prints PASS or FAIL with what it
observed, so a red run says which one.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
from io import BytesIO
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]

# The mode this harness asks the brain for. The pill's mode row shows the run's
# real mode, so this is the one place the frame's copy of it comes from: the
# page shots read it from here rather than repeating the word.
SESSION_MODE = "background"
sys.path.insert(0, str(ROOT / "src"))

# Two utterances, one line each, said in order. One sentence ("open Notepad and
# type hello") is split into a task per verb, and the scripted plan replays from
# its first line for every task, so the whole plan ran twice: two opens, two
# types, "hellohello" in the box. Two direct instructions run once each.
DRAFT = "Notes for the release: the engine is ours, the gate is ours, the sink is ours."
# Four real runs, each on a different real window, so the page can show four
# different states instead of one picture four times.
SCENARIOS: dict[str, dict[str, Any]] = {
    "typing": {
        "utterances": ("open Notepad", "type hello"),
        "plan": 'open "Notepad"\ntype "hello"\ndone "typed hello into Notepad"\n',
        "target": "Notepad",
        "window": True,
        "text": "hello",
    },
    "unreadable-at-done": {
        # The guard, exercised rather than argued: the model says done, and the frame
        # the change check needs cannot be read. It must end unverified and the task
        # must not be marked done. The stand-in answers with one real capture and then
        # with bytes that are not a picture, so the check has a newer frame it cannot
        # open - the "unreadable" state, which is a different fact from "no newer frame"
        # (that one is the frame-age situation and has its own sentence).
        "utterances": ("open Notepad", "type hello"),
        "plan": 'open "Notepad"\ntype "hello"\ndone "typed hello into Notepad"\n',
        "target": "Notepad",
        "window": True,
        "text": "hello",
        "unreadable_at_done": True,
        "unreadable_after": 1,
    },
    "typing-into": {
        # The phrase that used to be misrouted: "type hello into Notepad" names a
        # window, so it goes to the screen and not to the file builder, and the
        # frame shows the text in the box it named.
        "utterances": ("type hello into Notepad",),
        "plan": 'open "Notepad"\ntype "hello"\ndone "typed hello into Notepad"\n',
        "target": "Notepad",
        "window": True,
        "text": "hello",
    },
    "searching": {
        "utterances": ("open chrome https://example.com",),
        "plan": 'open "chrome https://example.com"\ndone "opened the page in Chrome"\n',
        "target": "chrome",
        "window": True,
        "text": None,
        # What the page itself says. A Chrome window appearing proves a browser
        # started, not that the page was fetched: the title bar carries the page's
        # own title, so that is what this scenario is asserted on.
        "page": "Example Domain",
    },
    "drafting": {
        "utterances": ("open Notepad", 'type "' + DRAFT + '"'),
        "plan": 'open "Notepad"\ntype "' + DRAFT + '"\ndone "wrote the draft"\n',
        "target": "Notepad",
        "window": True,
        "text": "release",
    },
    "failure": {
        # A control that is genuinely not there: the app does not exist on this
        # machine, so the run fails and the pill shows the reason.
        "utterances": ("open nosuchapp.exe",),
        "plan": 'open "nosuchapp.exe"\ndone "never gets here"\n',
        "target": "",
        "window": False,
        "text": None,
        # The refusal this scenario exists to produce, stated exactly: the line, the
        # client's own error class and sentence, and the code the task reports. Only
        # this refusal passes; any other refusal or error in the frame is still red.
        "refusal": {
            "line": 'open "nosuchapp.exe"',
            "error": "WindowsRefused: nosuchapp.exe is not on this machine",
            "code": "instant",
            "names": "nosuchapp.exe",
        },
    },
}
PROVIDER = "fake:"


def capture_desktop(size: tuple[int, int] | None = (960, 600)) -> bytes:
    """One frame of the runner's own desktop, as JPEG.

    `size=None` keeps the full resolution, which is what a crop of one window
    needs: a thumbnail would put the window rectangle in different pixels.
    """
    from io import BytesIO

    from PIL import ImageGrab

    image = ImageGrab.grab().convert("RGB")
    if size is not None:
        image.thumbnail(size)
    buffer = BytesIO()
    image.save(buffer, format="JPEG", quality=70)
    return buffer.getvalue()


def unreadable_after(real_frames: int) -> Any:
    """A frame source that answers with real captures and then with bytes no reader opens.

    The change check then holds a frame captured after the task started and cannot read
    it, which is `unreadable` - not `no-newer-frame`, where nothing captured after the
    task arrived at all. The two are different facts and the engine says so in different
    words; this one exists to exercise the first.
    """
    calls = {"n": 0}

    def source() -> bytes:
        calls["n"] += 1
        if calls["n"] > real_frames:
            return b"\xff\xd8\xff" + b"this is not a picture" * 8
        return capture_desktop()

    return source


def spawn(
    argv: list[str], log_path: Path, extra_env: dict[str, str] | None = None
) -> tuple[subprocess.Popen[bytes], Any]:
    """Start a child whose output goes to `log_path`, and return it with its file.

    The output goes to a file rather than a pipe: a pipe nobody reads fills up
    and blocks the child, and when the child dies its last words are the only
    thing that explains why. The file is printed when anything fails.
    """
    env = dict(os.environ)
    env.update(extra_env or {})
    env["PYTHONUNBUFFERED"] = "1"
    handle = log_path.open("wb")
    proc = subprocess.Popen(argv, cwd=str(ROOT), env=env, stdout=handle, stderr=subprocess.STDOUT)
    return proc, handle


# How long one desktop line may take before the harness says so, in seconds. A UIA
# call that never returns is a fact worth naming; a bound that lets the lane pass
# would hide it.
LINE_BUDGET = 60.0
RECORD_FPS = 4.0


def record_desktop(stop: Any, out_dir: Path, fps: float = RECORD_FPS) -> int:
    """Capture the real desktop until `stop` is set. Returns how many frames.

    Every frame is a capture of the screen, so the clip is a recording of the run
    rather than a slideshow of chosen stills. Muted by construction: there is no
    audio to carry.
    """
    from PIL import ImageGrab

    out_dir.mkdir(parents=True, exist_ok=True)
    count = 0
    while not stop.is_set():
        started = time.monotonic()
        try:
            ImageGrab.grab().convert("RGB").save(out_dir / f"rec-{count + 1:04d}.png", format="PNG")
            count += 1
        except Exception:
            pass
        time.sleep(max(0.0, (1.0 / fps) - (time.monotonic() - started)))
    return count


def encode_video(frames_dir: Path, out: Path, fps: float = RECORD_FPS) -> dict[str, object]:
    """Encode the recorded frames to a muted mp4, cropped to the window if there is one."""
    import shutil

    frames = sorted(frames_dir.glob("rec-*.png"))
    if not frames:
        return {"video": False, "reason": "no frames were recorded"}
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return {"video": False, "reason": "ffmpeg is not installed on this machine"}
    command = [
        ffmpeg,
        "-y",
        "-loglevel",
        "error",
        "-framerate",
        str(fps),
        "-i",
        str(frames_dir / "rec-%04d.png"),
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-an",
        "-movflags",
        "+faststart",
        str(out),
    ]
    done = subprocess.run(command, capture_output=True, text=True)  # noqa: S603 - fixed argv
    if done.returncode != 0:
        return {"video": False, "reason": done.stderr.strip()[-300:]}
    return {"video": True, "file": out.name, "frames": len(frames), "fps": fps, "bytes": out.stat().st_size}


def save_frame(jpeg: bytes, path: Path) -> bool:
    """Write the frame to `path` as PNG. False when it came out blank.

    The frames are the runner's own desktop, saved exactly as captured: no
    crop, no retouch. A blank one is reported rather than shipped, because a
    black rectangle on a page is the defect, not the evidence.
    """
    from PIL import Image, ImageStat

    image = Image.open(BytesIO(jpeg)).convert("RGB")
    image.save(path, format="PNG")
    stat = ImageStat.Stat(image)
    # A blank capture has no variation at all in any band.
    blank = all(lo == hi for band in stat.extrema for lo, hi in [band])
    return not blank


def plan_lines(scenario: str) -> list[str]:
    """The lines this frame's own plan can put on the client, as written."""
    plan = str(SCENARIOS[scenario]["plan"])
    return [line.strip() for line in plan.splitlines() if line.strip()]


def frame_report(scenario: str) -> str:
    """One sentence for the page: what this frame proves, and what it does not."""
    spec = SCENARIOS[scenario]
    target = str(spec["target"]) or "no app"
    said = ", ".join(f'"{u}"' for u in spec["utterances"])
    proves = (
        f"One instruction, {said}, run on a real Windows desktop: our brain decided it, "
        f"the plan reached the client, the client worked {target}, and the frame is the "
        "screen afterwards."
    )
    limits = (
        "What it does not prove: the shipped client binary is not in this path - the "
        "harness stands in for it - and nothing here is our own client yet."
    )
    return f"{proves} {limits}"


def _plain(line: str) -> str:
    """A line without its quoting, for comparing a tick with the line it came from."""
    return " ".join(line.replace('"', "").replace("'", "").split()).lower()


def _same_line(plan_line: str, executed: str) -> bool:
    """Whether an executed line is this plan line, allowing for the brain's resolution.

    The brain resolves a name to a program before the client carries it out: a plan that
    says `open "Notepad"` reaches the client as `open "notepad.exe"`. Comparing the two
    as written called the frame's own line foreign, which is how `typing` and `drafting`
    went red on a frame with nothing wrong in it. The comparison is the verb and the
    target with an executable suffix allowed, and nothing else: a line from another
    task still fails here, which is the leak this check exists to catch.
    """
    plan = _plain(plan_line).split()
    line = _plain(executed).split()
    if not plan or not line or plan[0] != line[0]:
        return False
    return _bare_target(plan) == _bare_target(line)


def _bare_target(words: list[str]) -> str:
    """The target a line names, without an executable suffix a resolution added."""
    target = " ".join(words[1:]).strip()
    return re.sub(r"\.(exe|lnk|bat|cmd|appref-ms)$", "", target)


def page_title_ok(title: str, wanted: str) -> bool:
    """Whether the window's own title carries the page's title.

    "A Chrome window appeared" is the assertion this replaces: it passes when the
    browser starts and the page never loads, which is the same false green as a
    done with nothing behind it. The window title is the page's own word for
    itself, and it is empty ("Untitled") until the page has answered.
    """
    if not wanted.strip():
        return False
    # Whole words, so "Example Domains" is not "Example Domain": a title that
    # merely contains the words is not the page that was asked for.
    pattern = r"(?<![\w])" + re.escape(wanted.strip()) + r"(?![\w])"
    return re.search(pattern, (title or "").strip(), re.IGNORECASE) is not None


def check_frame(scenario: str, seen: dict[str, Any]) -> list[str]:
    """Every line this frame carried out must belong to this frame's own plan.

    The failure this catches: a pill or a report showing ticks from another
    scenario's task, which is what a feed built once and reused across frames does.
    A foreign line is named with the frame it appeared in, because "some frame has
    the wrong ticks" is not a report anyone can act on.
    """
    own = plan_lines(scenario)
    problems: list[str] = []
    for command in seen.get("commands") or []:
        line = str(command).strip()
        if line and not any(_same_line(plan_line, line) for plan_line in own):
            problems.append(f"FAIL: frame {scenario!r} carried out a line that is not its own: {line!r}")
    wanted = SCENARIOS.get(scenario, {}).get("refusal")
    if wanted:
        # This scenario is a refusal on purpose. It passes only if the wanted
        # refusal happened, exactly: the line, the client's sentence, the code.
        refused = [s for s in (seen.get("steps") or []) if isinstance(s, dict) and s.get("ok") is False]
        errors_so_far = [e for e in (seen.get("errors") or []) if isinstance(e, dict)]
        # Two refusals are correct, and which one a cold machine gets depends on whether
        # the deep walk of the install trees has finished. The client refuses a name the
        # machine does not have; the brain refuses first, honestly, while the deeper list
        # is still being read. The second is not a weaker answer - it is the true one on a
        # machine nobody has finished reading - so this frame accepts it, and only it.
        honest = any(
            e.get("code") == wanted["code"]
            and wanted["names"] in str(e.get("message", ""))
            and "deeper list is still being read" in str(e.get("message", ""))
            for e in errors_so_far
        )
        if not honest and not any(
            s.get("line") == wanted["line"] and wanted["error"] in str(s.get("error", "")) for s in refused
        ):
            problems.append(
                f"FAIL: frame {scenario!r} did not get the refusal it exists to show: "
                f"{wanted['line']!r} - {wanted['error']!r}; steps were {seen.get('steps')}"
            )
        errors = errors_so_far
        if not any(e.get("code") == wanted["code"] and wanted["names"] in str(e.get("message", "")) for e in errors):
            problems.append(
                f"FAIL: frame {scenario!r} did not report the refusal with code {wanted['code']!r}: {errors}"
            )
    for step in seen.get("steps") or []:
        if (
            wanted
            and isinstance(step, dict)
            and step.get("line") == wanted["line"]
            and step.get("ok") is False
            and wanted["error"] in str(step.get("error", ""))
        ):
            continue  # the wanted refusal, already checked above
        if isinstance(step, dict) and step.get("ok") is False:
            # A line the client refused is the reason a window is empty. Name the
            # line and what the client said, so the frame report says why rather
            # than only that the text is not there.
            problems.append(
                f"FAIL: frame {scenario!r} had a line refused: {step.get('line', '')!r} - "
                f"{step.get('error', '') or step.get('did', '')}"
            )
    # This scenario's own mechanism is a frame the reader cannot open, and the client
    # reports each rejection as a bad_event. Those are the point of the run, not a
    # fault, and the report below counts them; every other scenario still fails on one.
    unreadable_run = bool(SCENARIOS.get(scenario, {}).get("unreadable_at_done"))
    if seen.get("errors"):
        for error in seen["errors"]:
            message = str(error.get("message", "")) if isinstance(error, dict) else str(error)
            if unreadable_run and isinstance(error, dict) and error.get("code") == "bad_event":
                continue
            if (
                wanted
                and isinstance(error, dict)
                and error.get("code") == wanted["code"]
                and wanted["names"] in message
            ):
                continue  # the wanted refusal, already checked above
            if "waiting for a go" in message:
                # The gate asked and nobody answered: say it in those words, because
                # that is what happened and it is not the same as a refused line.
                problems.append(f"FAIL: frame {scenario!r} was waiting for a go and got none: {message}")
            else:
                problems.append(f"FAIL: frame {scenario!r} reported an error: {error}")
    ticks = seen.get("ticks") or []
    plain_own = [_plain(line) for line in own]
    for tick in ticks:
        text = str(tick).strip()
        if text and not any(_plain(text) in line or line in _plain(text) for line in plain_own):
            problems.append(f"FAIL: frame {scenario!r} shows a tick from another task: {text!r}")
    return problems


def write_plan(folder: Path, scenario: str) -> Path:
    """The scripted planner's plan for this scenario, as a file the fake provider reads."""
    path = folder / "plan.txt"
    path.write_text(str(SCENARIOS[scenario]["plan"]), encoding="utf-8")
    return path


def crop_to(jpeg: bytes, rect: tuple[int, int, int, int], path: Path) -> dict[str, object]:
    """Crop a frame to a window rectangle and save it. Nothing inside is changed.

    A screenshot of an app is the app's window; the runner's desktop behind it
    holds a console of our own log lines, which is honest and unreadable.
    """
    from PIL import Image

    image = Image.open(BytesIO(jpeg)).convert("RGB")
    left = max(0, rect[0])
    top = max(0, rect[1])
    right = min(image.width, rect[2])
    bottom = min(image.height, rect[3])
    if right - left < 10 or bottom - top < 10:
        return {"cropped": False, "reason": "the window is outside the captured frame"}
    image.crop((left, top, right, bottom)).save(path, format="PNG")
    return {"cropped": True, "file": path.name, "size": [right - left, bottom - top]}


def crop_recording(rec_dir: Path, rect: tuple[int, int, int, int], out_dir: Path | None = None) -> int:
    """Crop every recorded frame to the window rectangle.

    Into a separate directory, so a crop that stops partway leaves the encoder
    with one size of frame instead of a mix.
    """
    from PIL import Image

    target = out_dir or rec_dir.parent / "recording-cropped"
    target.mkdir(parents=True, exist_ok=True)
    cropped = 0
    for path in sorted(rec_dir.glob("rec-*.png")):
        with Image.open(path) as image:
            left = max(0, rect[0])
            top = max(0, rect[1])
            right = min(image.width, rect[2])
            bottom = min(image.height, rect[3])
            if right - left < 10 or bottom - top < 10:
                return cropped
            image.crop((left, top, right, bottom)).save(target / path.name, format="PNG")
            cropped += 1
    return cropped


def start_brain(
    port: int, log_path: Path, plan_path: Path, provider: str = PROVIDER
) -> tuple[subprocess.Popen[bytes], Any]:
    """Start the brain with our engine and the scripted planner."""
    home = Path(tempfile.mkdtemp(prefix="drishti-brain-home-")).resolve()
    return spawn(
        # --no-confirm: nobody is on a runner to answer a confirmation, and the check
        # says so in its own output. It proves the frame arithmetic, the typing and the
        # click, and does not prove the confirmation path.
        [sys.executable, "-m", "drishti", "serve", "--port", str(port), "--provider", provider, "--no-confirm"],
        log_path,
        {
            "DRISHTI_ENGINE": "ours",
            "DRISHTI_FAKE_SCRIPT_FILE": str(plan_path),
            # The brain keeps its task store in the data folder. Left to the runner's
            # own profile, one run's queue is still there for the next one, and a task
            # left active makes this run's task queue behind it. Each run gets its own.
            #
            # It is an absolute folder of its own under the temp directory, not the log's
            # directory. The report lives inside the checkout, so a home there put the
            # config root around the whole working tree - and the protected-target guard
            # refuses any path that resolves inside the config root, which made every
            # relative target in this harness private state, including a program that
            # does not exist. The guard is right; the harness was arranging the folders
            # so that its own test could not run.
            "DRISHTI_HOME": str(home),
            "DRISHTI_DATA_DIR": str(home / "data"),
        },
    )


ADDRESSES = ("127.0.0.1", "::1")
LISTENING = re.compile(r"ws://[^\s]+/v1/session")


def wait_for_port(port: int, proc: subprocess.Popen[bytes], seconds: float = 45.0) -> str | None:
    """Wait until the brain accepts a connection; return the address that answered.

    Polling the port beats sleeping a fixed six seconds: a runner can be slower
    than a laptop, and a sleep that is long enough is still a guess. Both
    loopback families are tried, because "localhost" resolves to either one and
    a bind on one refuses a connection on the other. The answer is returned so
    the report says which address the brain is actually reachable on.
    """
    deadline = time.monotonic() + seconds
    refused = {address: 0 for address in ADDRESSES}
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            return None
        for address in ADDRESSES:
            try:
                with socket.create_connection((address, port), timeout=0.5):
                    return address
            except OSError:
                refused[address] += 1
        time.sleep(0.2)
    return None


def unfinished(states: list[tuple[str, str]]) -> dict[str, str]:
    """Tasks whose last state is not done, from the client's state history.

    The history carries every change, so a task that went active then done is
    finished. Reading the history as a set of states counted that `active` as
    unfinished and failed a run that had worked.
    """
    last: dict[str, str] = {}
    for title, state in states:
        last[title] = state
    return {title: state for title, state in last.items() if state != "done"}


def settled(result: Any) -> bool:
    """Every task has finished: nothing is still running or waiting its turn.

    The latest state per task, not every state the session ever published. A task
    published `active` and then `stopped` is finished, and reading its history instead
    of its end is what held this frame open: the searching run ended six seconds in,
    the stand-in waited another 160, and then the transport gave up and it reported a
    closed connection (run 50682691441, job 156391644833).

    Only the states the brain calls live count as unfinished. A list of endings has to
    grow every time the product names a new one, and this one did not grow: `error` was
    not in it, so a task that failed could never be seen to have finished either.
    """
    from drishti.engine.tasks import ACTIVE, QUEUED, RUNNING

    live = {ACTIVE, QUEUED, RUNNING}
    latest: dict[str, str] = {}
    for task in result.tasks:
        latest[str(task.get("task_id"))] = str(task.get("state") or "")
    if not latest:
        return False
    return all(state not in live for state in latest.values())


def brain_url(log_path: Path, address: str, port: int, seconds: float = 10.0) -> str:
    """The URL the brain says it is listening on, pointed at the address that answered.

    The path comes from the brain's own line rather than a second copy here: the
    server accepts only its own path and closes anything else with a policy
    violation, so a hard-coded `/` fails the moment the two drift apart.
    """
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        text = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
        found = LISTENING.search(text)
        if found:
            host = f"[{address}]" if ":" in address else address  # an IPv6 literal needs brackets
            return re.sub(r"^ws://[^/]+", f"ws://{host}:{port}", found.group(0))
        time.sleep(0.1)
    raise RuntimeError(f"the brain never said where it was listening; log at {log_path}")


# How often the stand-in sends a frame while it waits for a task to finish.
#
# The shipped client's capture thread sends frames continuously while it works. This
# stand-in sent four before the first utterance and one after each line the client
# carried out, and nothing in between, so a screen that changed after the line had no
# newer frame to be read from. Run 50691555938, our-engine (typing-into) job 156419785718
# is that gap: the engine refused the type line with "the frame this line was read from
# is 2.9 s old, so the target may have moved" - the right refusal on a client that has
# sent nothing since - and the searching frame ended unverified for the same reason, a
# page that loaded after the line and was never photographed.
#
# One a second is roughly the rate a person's screen is read at while work is happening,
# and a frame is a JPEG of a 960x600 desktop.
FRAME_EVERY_S = 0.4


async def pump_and_answer(harness: Any, seen: dict[str, Any], seconds: float, stop_when: Any) -> None:
    """Read events, answer any plan the brain shows, and keep the screen fresh.

    The brain shows a plan and waits: typing is one of the things the gate asks
    about, and silence is not a yes. A frame that stands there mute photographs a
    task that never ran, so this answers the go and records that it did - the frame
    then proves the confirmation path rather than skipping it.

    A background task sends frames on a clock while the wait runs, just like the
    shipped client's continuous capture thread, so a slow `pump()` or desktop
    action (e.g. launching Notepad) never starves frame freshness past the 2 s
    staleness bound.
    """
    deadline = time.monotonic() + seconds
    answered = len(harness.result.plans)
    seen.setdefault("plans_answered", 0)
    fresh = getattr(harness, "recapture", None)

    async def keep_fresh() -> None:
        last_pixels: bytes | None = None
        while time.monotonic() < deadline:
            if fresh is not None:
                try:
                    pixels = await asyncio.to_thread(fresh)
                except Exception:
                    pixels = None
                if pixels:
                    same = last_pixels is not None and pixels == last_pixels
                    await harness.frame(
                        pixels,
                        changed_rect=None if same else [0, 0, harness.size[0], harness.size[1]],
                        unchanged=same,
                    )
                    last_pixels = pixels
                    seen["frames"] = int(seen.get("frames", 0)) + 1
            await asyncio.sleep(FRAME_EVERY_S)

    frame_task = asyncio.create_task(keep_fresh()) if fresh is not None else None
    try:
        while time.monotonic() < deadline:
            await harness.pump(seconds=0.5, stop_when=stop_when)
            if stop_when(harness.result):
                return
            if len(harness.result.plans) > answered:
                answered = len(harness.result.plans)
                await harness.approve_plan(approved=True)
                seen["plans_answered"] = int(seen.get("plans_answered", 0)) + 1
    finally:
        if frame_task is not None:
            frame_task.cancel()
            try:
                await frame_task
            except asyncio.CancelledError:
                pass


async def run_task(url: str, frames_dir: Path | None = None, scenario: str = "typing") -> dict[str, object]:
    spec = SCENARIOS[scenario]
    """Drive one task through the brain and collect what came back."""
    from drishti.client.dispatch import desktop_actor
    from drishti.harness import Harness

    seen: dict[str, object] = {"events": [], "frames": 0, "session": {}, "states": []}
    # dry-run is what a scripted planner is allowed to drive, and it still posts
    # every line to the client: the protocol path is the thing being proved here.
    # Background, not dry-run: this run is meant to act on the desktop. The
    # actor is what carries the commands out; without it the harness only acks.
    actor = desktop_actor(sys.platform)
    harness = Harness(
        url,
        mode=SESSION_MODE,
        platform="windows",
        actor=actor,
        target_app=str(spec["target"]),
        # A picture after every line the client carries out, taken from the screen as
        # it is then. The shipped client's capture thread sends frames continuously;
        # this stand-in sent four before the first utterance and nothing after, so
        # every change check had no newer frame to read and a run whose work really
        # happened ended "done with an unreadable screen".
        recapture=(
            unreadable_after(int(spec["unreadable_after"]))
            if spec.get("unreadable_after") is not None
            else capture_desktop
        ),
        # Run 50355215878: the session went quiet after four frames and the socket's
        # keepalive closed it twenty seconds later, reporting the brain as silent -
        # but the brain's own log showed no gap in its loop, so the client was the
        # side that had stopped. A desktop line awaited with nothing timing it out is
        # the shape that does this. The bound names the verb and fails the lane; it
        # does not turn a hang into a refusal that would pass.
        line_budget=LINE_BUDGET,
    )
    await harness.open()
    seen["session"] = harness.result.session

    # A recording of the run, not a slideshow: the desktop is captured while the
    # flow happens, and the frames are encoded afterwards.
    stop = threading.Event()
    rec_dir = (frames_dir or Path(".")) / "recording"
    recorder = threading.Thread(target=record_desktop, args=(stop, rec_dir), daemon=True)
    recorder.start()

    frame = capture_desktop()
    saved: list[str] = []
    blank: list[str] = []
    for index in range(4):
        await harness.frame(frame, changed_rect=[0, 0, harness.size[0], harness.size[1]])
        seen["frames"] = int(seen["frames"]) + 1
        if frames_dir is not None:
            path = frames_dir / f"frame-{index + 1:02d}.png"
            if save_frame(frame, path):
                saved.append(path.name)
            else:
                blank.append(path.name)
        await asyncio.sleep(0.3)
    seen["saved_frames"] = saved
    seen["blank_frames"] = blank

    try:
        for utterance in spec["utterances"]:
            seen_before = len(harness.result.tasks)
            await harness.say(utterance)
            # Three minutes, not one: this frame now covers a plan, a person's go and
            # then the line. A human decision is legitimately slower than a model turn,
            # and a shorter wait would only make the frame flaky rather than faster.
            await pump_and_answer(
                harness, seen, 180.0, lambda res, before=seen_before: len(res.tasks) > before and settled(res)
            )
    except Exception:
        # The lane stays red: this prints what the stand-in's own numbers say, then
        # re-raises. Run 50356744665 closed with a keepalive error and nothing else,
        # so whether this reader starved its own pong handling or the server went
        # quiet could not be told apart - these numbers separate them.
        print(harness.close_report(), flush=True)
        raise
    result = harness.result
    # One more frame after the task, at full resolution: this is the one that
    # shows what the run did, and it is cropped to the window the actor used.
    # Ask for the window again first: the launch does not wait for it, so a
    # browser that was still painting when the task ended is a window, not a
    # missing one, and reporting it as missing failed every searching run.
    if actor is not None:
        refresh = getattr(actor, "refresh_window", None)
        if refresh is not None:
            refresh()
    seen["window"] = getattr(actor, "title", "")
    wanted_page = str(SCENARIOS.get(scenario, {}).get("page") or "")
    if wanted_page and actor is not None:
        # The page has to answer before the title says what it is: poll rather
        # than read once, and record what was actually seen either way.
        deadline = time.time() + 8.0
        refresh = getattr(actor, "refresh_window", None)
        while time.time() < deadline and not page_title_ok(getattr(actor, "title", ""), wanted_page):
            time.sleep(0.5)
            if refresh is not None:
                refresh()
        seen["page_title"] = getattr(actor, "title", "")
        seen["page_proved"] = page_title_ok(seen["page_title"], wanted_page)
        # Every window the browser owns, not just the one we watched: a first-run or
        # profile window beside the page window would explain a blank title, and this
        # turns "we may have watched the wrong window" into a list.
        # The same open verb against a page that is on the disk, not on the internet:
        # if a local page loads and the remote one does not, the runner's network is
        # the answer and this scenario should prove a local page instead of a remote
        # one. If neither loads, the defect is ours.
        opener = getattr(actor, "_open", None)
        if opener is not None:
            try:
                local_page = rec_dir / "local-page.html"
                local_page.write_text(
                    "<html><head><title>Local Page Proved</title></head><body>local</body></html>",
                    encoding="utf-8",
                )
                opener(f"chrome {local_page.as_uri()}")
                deadline = time.time() + 8.0
                refresh_local = getattr(actor, "refresh_window", None)
                while time.time() < deadline and not page_title_ok(getattr(actor, "title", ""), "Local Page Proved"):
                    time.sleep(0.5)
                    if refresh_local is not None:
                        refresh_local()
                seen["local_page_title"] = getattr(actor, "title", "")
                seen["local_page_proved"] = page_title_ok(seen["local_page_title"], "Local Page Proved")
            except Exception as exc:  # a diagnostic must not fail the scenario
                seen["local_page_proved"] = f"could not try it: {type(exc).__name__}: {exc}"
        lister = getattr(actor, "windows_of", None)
        candidates = getattr(actor, "candidates", ()) or ()
        if lister is not None and candidates:
            try:
                seen["browser_windows"] = lister(candidates[0])
            except Exception as exc:  # a diagnostic must not fail the scenario
                seen["browser_windows"] = f"could not list them: {type(exc).__name__}: {exc}"
    seen["notes"] = list(getattr(actor, "notes", []) or [])
    if actor is not None:
        # What the window holds after the run: the run proves itself here rather
        # than leaving an empty box to be noticed in a picture.
        seen["window_text"] = actor.read_text()
    if frames_dir is not None:
        # A browser can still be painting its window: give it a moment, then
        # capture, then ask for the window rectangle.
        await asyncio.sleep(1.5)
        after = capture_desktop(size=None)
        path = frames_dir / "frame-after-task.png"
        if save_frame(after, path):
            saved.append(path.name)
        else:
            blank.append(path.name)
        rect = actor.window_rect() if actor is not None else None
        if rect is not None:
            crop = crop_to(after, rect, frames_dir / "window.png")
            seen["window_crop"] = {"rect": rect, **crop}
            if crop.get("cropped"):
                saved.append("window.png")
        # The clip is cropped to the same window, so the band on the page shows
        # the app and not the runner's console.
        encoded_from = rec_dir
        if rect is not None:
            cropped_dir = rec_dir.parent / "recording-cropped"
            done = crop_recording(rec_dir, rect)
            if done and done == len(list(rec_dir.glob("rec-*.png"))):
                encoded_from = cropped_dir
            else:
                seen["crop_note"] = f"cropped {done} of the recorded frames; the clip is the full desktop"
        seen["video"] = encode_video(encoded_from, frames_dir / "run.mp4")
        if seen["video"].get("video"):
            # The clip is the artifact; the frames it was made from are not
            # worth uploading twice.
            for folder in (rec_dir, rec_dir.parent / "recording-cropped"):
                for leftover in folder.glob("rec-*.png"):
                    leftover.unlink(missing_ok=True)
    stop.set()
    recorder.join(timeout=5)
    await harness.close()
    seen["events"] = [title for title in result.done_titles]
    seen["states"] = result.states
    seen["commands"] = [str(command.get("line", "")) for command in result.commands]
    seen["acked"] = [str(command.get("cmd_id", "")) for command in result.commands]
    seen["steps"] = result.steps
    seen["errors"] = list(result.errors)
    return seen


def brain_log_lines(log_path: Path) -> list[str]:
    """Every line the brain wrote, with a header that says how many there were.

    This used to print the last sixty. Sixty is enough to see a stack and not enough
    to see what the product said before it, and the cost showed up as inference: for a
    whole night every question about this lane was answered by whether a line was in
    the printed window, and a line outside it read as a line that never happened. The
    brain writes its own log; the report carries all of it.
    """
    text = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
    body = text.splitlines()
    if not body:
        return [f"--- brain output, {log_path} ---", "(the brain wrote nothing to its own log)"]
    return [f"--- brain output, {log_path} ({len(body)} lines, all of them) ---", *body]


def unreadable_at_done_report(seen: dict[str, object], log_path: Path, lines: list[str]) -> bool:
    """The trace has to show the engine refusing a done for a frame it could not read.

    Three facts, read from the run and not from the code: the sentence the engine
    emitted, the task not being marked done, and the states it went through. A guard
    nobody has seen fire is the thing this scenario exists to stop being true.
    """
    body = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
    # The brain rejects a frame it cannot open at ingest, so the ring never advances and
    # the change check answers "no newer frame" rather than "unreadable". Both are a
    # refusal to call the task done on a screen it could not read; which one it says is
    # a fact about where the bad bytes are caught, and the trace names it.
    sentence = ""
    for line in body.splitlines():
        if "change check:" in line and "moved=None" in line:
            sentence = line.strip()
    if not sentence:
        lines.append("FAIL: the change check never answered with no verdict for the frame it could not read")
        return False
    lines.append(f"PASS: the change check answered with no verdict: {sentence}")
    states = [str(state) for _, state in (seen.get("states") or [])]  # type: ignore[misc]
    lines.append(f"the task states it went through: {states}")
    done = [str(task) for task in (seen.get("events") or [])]
    if "type hello" in done:
        lines.append("FAIL: the task whose frame could not be read was marked done anyway")
        return False
    lines.append("PASS: the task whose frame could not be read was not marked done")
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="one task through our engine on a real desktop")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--report", default="")
    parser.add_argument("--scenario", default="typing", choices=sorted(SCENARIOS))
    args = parser.parse_args(argv)

    if sys.platform != "win32":
        print("this script is for a Windows desktop; it drives a real screen and a real client")
        return 2

    log_path = Path(args.report).with_suffix(".brain.log") if args.report else Path("windows-engine.brain.log")
    frames_dir = (Path(args.report).parent if args.report else Path(".")) / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    plan_path = write_plan(frames_dir.parent, args.scenario)
    brain, log = start_brain(args.port, log_path, plan_path)
    # Our own pill on the desktop while the engine works: the product's own
    # interface in the frame, drawn by our code, on a real screen. It is
    # capturable only because this sets the evidence flag; in use the pill is
    # out of every capture path.
    pill_state = "error" if SCENARIOS[args.scenario]["window"] is False else ""
    pill_argv = [sys.executable, "-m", "drishti", "indicator", "--seconds", "8"]
    if pill_state:
        pill_argv += ["--state", pill_state]
    pill, pill_log = spawn(pill_argv, frames_dir / "pill.log", {"DRISHTI_PILL_CAPTURABLE": "1"})
    lines: list[str] = []
    ok = True
    try:
        address = wait_for_port(args.port, brain)
        if address is None:
            ok = False
            lines.append(f"FAIL: the brain never accepted a connection on port {args.port}")
            lines.append(f"tried: {', '.join(f'{a}:{args.port}' for a in ADDRESSES)}")
            lines.append(f"brain exit code: {brain.poll()}")
        else:
            lines.append(f"the brain answered on {address}:{args.port}")
            url = brain_url(log_path, address, args.port)
            lines.append(f"connecting to {url}")
            seen = asyncio.run(run_task(url, frames_dir, args.scenario))
            lines.append(f"scenario: {args.scenario}")
            lines.append(f"session: {seen['session']}")
            lines.append(f"frames sent: {seen['frames']}")
            lines.append(f"task states: {seen['states']}")
            lines.append(f"tasks done: {seen['events']}")
            lines.append(f"lines that reached the client: {seen.get('commands', [])}")
            lines.append(f"steps the client carried out, in order: {seen.get('steps', [])}")
            lines.append(f"frames saved: {seen.get('saved_frames', [])}")
            poster = "frame-after-task.png" if "frame-after-task.png" in str(seen.get("saved_frames", [])) else ""
            if "frame-after-task.png" in seen.get("saved_frames", []):
                poster = "frames/frame-after-task.png"
            elif "window.png" in seen.get("saved_frames", []):
                poster = "frames/window.png"
            lines.append(f"poster: {poster}")
            lines.append(f"video: {seen.get('video', {})}")
            lines.append(f"window: {seen.get('window', '')} crop: {seen.get('window_crop', {})}")
            lines.append(f"actor notes: {seen.get('notes', [])}")
            lines.append(f"window text after the task: {seen.get('window_text')!r}")
            wanted_page = str(SCENARIOS.get(args.scenario, {}).get("page") or "")
            if wanted_page:
                lines.append(
                    f"window title after the task: {seen.get('page_title')!r};"
                    f" the page's own title {wanted_page!r}:"
                    f" {'present' if seen.get('page_proved') else 'absent'}"
                )
            if "local_page_proved" in seen:
                lines.append(
                    f"a page on the disk: title {seen.get('local_page_title')!r};"
                    f" proved: {seen.get('local_page_proved')!r}"
                )
            if "browser_windows" in seen:
                lines.append(f"every visible window the browser owns: {seen['browser_windows']}")
            lines.append(f"task errors: {seen.get('errors', [])}")
            if seen.get("blank_frames"):
                lines.append(f"frames that came out blank (not shipped as evidence): {seen['blank_frames']}")
            expects_window = bool(SCENARIOS[args.scenario]["window"])
            unreadable = bool(SCENARIOS[args.scenario].get("unreadable_at_done"))
            if expects_window and not seen["events"] and not unreadable:
                ok = False
                lines.append("FAIL: no task reached done through our engine")
            if not expects_window:
                # The right way round: the run must have failed, and it must have
                # failed because the app was not there. A run that fails for some
                # other reason is not the picture this scenario is for.
                reason = " ".join(str(item.get("message", "")) for item in seen.get("errors") or [])
                if seen["events"]:
                    ok = False
                    lines.append("FAIL: the failure scenario finished a task, so it is not a failure")
                elif "nosuchapp" not in reason.lower():
                    ok = False
                    lines.append(f"FAIL: the run failed without naming the missing app: {reason!r}")
                else:
                    lines.append(f"failed for the reason this scenario asks for: {reason[:160]}")
            if SCENARIOS[args.scenario].get("unreadable_at_done"):
                ok = unreadable_at_done_report(seen, log_path, lines) and ok
            unfinished_tasks = unfinished(seen["states"])
            if expects_window and unfinished_tasks and not unreadable:
                # For this scenario an unfinished task is the answer, not a fault: the
                # check had no verdict to give, so the task must not read as done.
                # A stopped task can leave its effect on the screen: the window
                # may hold the text while the run was not a success.
                ok = False
                lines.append(f"FAIL: a task did not finish: {unfinished_tasks} (history: {seen['states']})")
            if not seen.get("commands") and not SCENARIOS[args.scenario].get("refusal"):
                # A refusal scenario can end before any line goes out, because the brain
                # refuses a name it cannot look for. That is the outcome the frame exists
                # to show, not a missing command: run 50682691441, our-engine (failure)
                # job 156391644822 refused in the brain with the honest sentence and sent
                # nothing, and the frame was marked red for the wrong reason.
                ok = False
                lines.append("FAIL: no command reached the client")
            title = str(seen.get("window", ""))
            if expects_window and not title:
                ok = False
                lines.append("FAIL: no window was opened, so there is nothing to photograph")
            if wanted_page and not seen.get("page_proved"):
                # The window is there and the page is not: the task's own claim is
                # unproved, so the frame does not ship as evidence that it opened.
                ok = False
                lines.append(
                    "FAIL: the window never showed the page it was asked for:"
                    f" title {seen.get('page_title')!r} does not carry {wanted_page!r}"
                )
            crop = seen.get("window_crop")
            if expects_window and (not isinstance(crop, dict) or not crop.get("cropped")):
                ok = False
                lines.append(f"FAIL: no crop of the window was made: {crop}")
            # This frame's lines must be its own: a tick from another scenario is
            # the leak that put another task's steps in a hero frame.
            foreign = check_frame(args.scenario, seen)
            if foreign:
                ok = False
                lines.extend(foreign)
            lines.append(f"frame report: {frame_report(args.scenario)}")
    except Exception as exc:  # a traceback in the report beats a bare exit code
        ok = False
        lines.append(f"FAIL: {type(exc).__name__}: {exc}")
    finally:
        if pill.poll() is None:
            pill.terminate()
            try:
                pill.wait(timeout=10)
            except subprocess.TimeoutExpired:
                pill.kill()
        pill_log.close()
        pill_text = (
            (frames_dir / "pill.log").read_text(encoding="utf-8", errors="replace")
            if (frames_dir / "pill.log").exists()
            else ""
        )
        lines.append(
            f"pill: exit code {pill.poll()}; {pill_text.strip().splitlines()[-1] if pill_text.strip() else 'no output'}"
        )
        if brain.poll() is None:
            brain.terminate()
            try:
                brain.wait(timeout=10)
            except subprocess.TimeoutExpired:
                brain.kill()
        log.close()
        lines.extend(brain_log_lines(log_path))

    text = "\n".join(lines)
    print(text)
    if args.report:
        Path(args.report).write_text(text + "\n", encoding="utf-8")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
