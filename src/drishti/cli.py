"""The Drishti command line."""

from __future__ import annotations

import argparse
import asyncio
import ctypes
import time
import json
import shutil
import sys
from pathlib import Path
from typing import Any

from . import APP_NAME, __version__
from .config import ensure_config_dir
from .deliver import build, route
from .free_models import FREE_VISION_MODELS, config_block
from .tasks import TaskOutcome, split_tasks, summarize


def _cmd_make(args: argparse.Namespace) -> int:
    try:
        artifact = build(args.instruction, args.out, kind=args.format)
    except Exception as exc:
        print(f"could not build the file: {exc}")
        return 1
    print(f"{artifact.kind}: {artifact.path}  ({artifact.bytes} bytes)")
    return 0


def _screen_runner(instruction: str) -> dict[str, Any]:
    """No screen runner is wired into this command, and this says so.

    `drishti do` builds files, runs recorded skills and answers questions. Running a
    task on the screen is a session operation: the `run_task` op the brain serves over
    its websocket (`drishti serve` plus the client), or the engine's own
    `python -m vendored run --text ...`. Neither is a function this command can call,
    and `vendored.tasks.routines` never held a runner at all: it has Step, Routine and
    Recording, and no `run_task`.

    The old code imported that missing name, so every screen goal reported "the screen
    engine is not reachable in this install" while the engine was there and simply was
    not this command's to run. Until this command has a runner, it says that instead.
    """
    return {
        "ok": False,
        "summary": (
            f'no screen runner in this command: run `python -m vendored run --text "{instruction}"`, '
            "or `drishti serve` with the client"
        ),
        "reason": "no screen runner in this command",
        "steps": 0,
    }


def _run_skill_with_browser(goal: str, skills_root: str) -> Any:
    """Run a recorded skill: on a live page when it is a browser task, else plainly."""
    from .record import Recording
    from .skillrun import browser_steps, recorded_url, run_skill
    from .skills import load_skills, match

    catalogue = load_skills(Path(skills_root)) if Path(skills_root).is_dir() else []
    found = match(goal, catalogue)
    if found is None:
        return run_skill(goal, root=skills_root, skills=catalogue)
    recording = Recording.load(found.path)
    url = recorded_url(recording) if recording is not None else ""
    if recording is None or not url:
        return run_skill(goal, root=skills_root, skills=catalogue)
    try:
        from .browser.cdp import open_page
    except Exception:
        return run_skill(goal, root=skills_root, skills=catalogue)
    try:
        chrome, page = open_page("about:blank")
    except Exception:
        return run_skill(goal, root=skills_root, skills=catalogue)
    try:
        resolve, execute = browser_steps(page, recording)
        return run_skill(goal, root=skills_root, skills=catalogue, resolve=resolve, execute=execute)
    finally:
        page.close()
        chrome.close()


def _cmd_do(args: argparse.Namespace) -> int:
    """Several instructions in one breath, run in order, recorded in the task store."""
    from .scheduler import Scheduler

    try:
        from .engine.tasks import TaskStore
    except Exception as exc:
        print(f"the engine's task store is not importable: {exc}")
        return 1
    try:
        store = TaskStore(str(ensure_config_dir() / "tasks.sqlite"))
    except Exception:
        store = TaskStore(":memory:")

    def run_one(goal: str) -> dict[str, Any]:
        # The intent gate runs before anything is queued or routed.
        from .intent import classify, refusal, should_act

        intent = classify(goal)
        if not should_act(intent):
            return {"ok": True, "summary": refusal(intent), "steps": 0, "reason": intent.kind}
        # A skill with a recording runs its fixed steps; the model is asked only
        # at a gap. Anything else falls through to the normal path below.
        outcome = _run_skill_with_browser(goal, args.skills)
        if outcome.matched and outcome.recorded:
            return {
                "ok": outcome.ok,
                "summary": outcome.summary(),
                "steps": len(outcome.done),
                "reason": outcome.reason,
            }
        if route(goal) == "artifact":
            try:
                artifact = build(goal, args.out)
            except Exception as exc:
                return {"ok": False, "summary": f"{type(exc).__name__}: {exc}", "steps": 0, "reason": str(exc)}
            return {"ok": True, "summary": f"{artifact.kind}: {artifact.path}", "steps": 1, "reason": ""}
        return _screen_runner(goal)

    splitter = (lambda text: [text.strip()] if text.strip() else []) if args.no_split else split_tasks
    scheduler = Scheduler(store, split=splitter)
    try:
        results = scheduler.run(
            args.instruction,
            run_one,
            on_start=lambda step: print(f"[{step.index}/{step.total}] {step.task.title}"),
        )
    finally:
        store.close()
    if not results:
        print("nothing to do")
        return 1
    for item in results:
        mark = "ok" if item.get("ok") else "failed"
        print(f"  {mark}: {item['task']} - {item.get('summary', '')}")
    print(
        summarize(
            [
                TaskOutcome(**{k: item.get(k, "") for k in ("task", "ok", "summary", "steps", "reason")})
                for item in results
            ]
        )
    )
    return 0 if all(item.get("ok") for item in results) else 1


def _cmd_free_models(args: argparse.Namespace) -> int:
    for model in FREE_VISION_MODELS:
        print(f"{model.id}\n  ctx {model.context:,}  in {'+'.join(model.inputs)}\n  {model.note}")
    print()
    print(config_block())
    return 0


def _cmd_doctor(args: argparse.Namespace) -> int:
    checks: list[tuple[str, bool, str]] = []

    checks.append(("python", sys.version_info >= (3, 11), sys.version.split()[0]))
    try:
        import vendored  # noqa: F401

        engine = True
        detail = "vendored engine imports"
    except Exception as exc:
        engine = False
        detail = str(exc)
    checks.append(("engine", engine, detail))
    client = shutil.which("freefall-windows") or shutil.which("freefall-windows.exe")
    checks.append(("windows client", bool(client), client or "not on PATH; install the MSI"))
    checks.append(("ffmpeg (mp4)", bool(shutil.which("ffmpeg")), shutil.which("ffmpeg") or "optional"))
    try:
        import faster_whisper  # noqa: F401

        whisper = True
        detail = "installed"
    except Exception:
        whisper = False
        detail = "pip install faster-whisper (needed for stt.backend=whisper)"
    checks.append(("faster-whisper", whisper, detail))
    checks.append(("config dir", True, str(ensure_config_dir())))
    for name, ok, detail in checks:
        print(f"{'OK ' if ok else 'FIX'} {name}: {detail}")
    return 0 if engine else 1


async def _hold_open() -> None:
    """Keep the server running until the process is stopped.

    stdin held the brain open when a client launched it: the read returns when
    that client goes away. But stdin already at end of file is not a
    supervisor. Under CI it is /dev/null, and reading it ended the brain the
    instant it printed its line, so nothing was ever listening and a client got
    "connection refused" from a process that had exited 0. End of file on the
    first read means there is no supervisor, so the server waits to be killed.
    """
    loop = asyncio.get_running_loop()
    first = await loop.run_in_executor(None, sys.stdin.readline)
    if first:
        await loop.run_in_executor(None, sys.stdin.read)
    await loop.create_future()


def _cmd_status(args: argparse.Namespace) -> int:
    """Say, from the code that would be built, which pieces are ours."""
    from .engine.select import report

    for name, value in report(args.engine).items():
        print(f"{name}: {value}")
    return 0


def _cmd_serve(args: argparse.Namespace) -> int:
    """Run the brain the Windows client talks to, over loopback WebSocket."""
    try:
        from .config import Config
        from vendored.server import Hub, ws_logger
        from websockets.asyncio.server import serve
    except Exception as exc:
        print(f"the engine is not importable here: {exc}")
        return 1

    async def main() -> None:
        cfg = Config(provider=args.provider, decider=args.decider, data_dir=str(ensure_config_dir()))
        hub = Hub(cfg)  # type: ignore[no-untyped-call]
        # ws_logger drops the "opening handshake failed" line a bare port probe
        # causes: the macOS client and CI both connect and close to ask whether a
        # brain is listening, and that is not a failure.
        async with serve(
            hub.websocket, "127.0.0.1", args.port, max_size=8 << 20, origins=[None], logger=ws_logger()
        ) as server:
            port = list(server.sockets)[0].getsockname()[1]
            print(f"{APP_NAME} brain listening on ws://127.0.0.1:{port}/v1/session", flush=True)
            print(f"start our client with: {APP_NAME.lower()} client --url ws://127.0.0.1:{port}/v1/session")
            print("start the prebuilt client with: freefall-windows --brain ws://127.0.0.1:%d/v1/session" % port)
            await _hold_open()

    asyncio.run(main())
    return 0


def _cmd_skills(args: argparse.Namespace) -> int:
    from .record import Recording
    from .skills import SkillError, import_skill, load_skills, match, warnings_for

    if args.import_from:
        try:
            imported = import_skill(Path(args.import_from), Path(args.root), overwrite=args.overwrite)
        except SkillError as exc:
            print(f"could not import: {exc}")
            return 1
        print(f"imported {imported.name} into {imported.path}")
        for note in warnings_for(imported):
            print(f"  note: {note}")
        return 0

    skills = load_skills(Path(args.root))
    if not skills:
        print(f"no skills under {args.root}")
        return 0
    if args.request:
        chosen = match(args.request, skills)
        if chosen is None:
            print("no skill matches that request")
            return 1
        print(f"{chosen.name}  ({chosen.path})")
        for step in chosen.steps:
            print(f"  - {step}")
        recording = Recording.load(chosen.path)
        if recording is not None:
            print(
                f"  recorded: {len(recording.steps)} steps"
                + (" (uses points - breaks if the window moves)" if recording.uses_points else "")
            )
        return 0
    for skill in skills:
        recording = Recording.load(skill.path)
        recorded = f", {len(recording.steps)} recorded steps" if recording else ""
        print(f"{skill.name}: {len(skill.steps)} steps{recorded} - when: {', '.join(skill.when)}")
    return 0


def _cmd_indicator(args: argparse.Namespace) -> int:
    """Show the pill, or write its design preview, or walk it through its states."""
    if args.preview:
        from .pill.preview import write_preview

        path = write_preview(args.preview, scale=args.scale)
        print(f"design preview: {path}")
        print("rendered from the widget's own drawing code, not a screenshot")
        return 0
    import time

    from .indicator import build

    indicator = build(gui=not args.headless)
    states = [args.state] * 60 if args.state else ["idle", "listening", "thinking", "acting", "stopped", "idle"]
    for state in states:
        indicator.feed("client.state", state=state)
        time.sleep(args.seconds)
    return 0


def _cmd_models(args: argparse.Namespace) -> int:
    print(json.dumps([m.id for m in FREE_VISION_MODELS], indent=2))
    return 0


def _cmd_capture_probe(args: argparse.Namespace) -> int:
    """Report the capture ladder: which rungs exist here and which one serves."""
    from .capture.ladder import CaptureUnavailable, frame_stats
    from .capture.win_capture import default_ladder

    ladder = default_ladder()
    if not args.grab:
        print(json.dumps(ladder.describe(), indent=2))
        return 0
    try:
        img = ladder.grab(_ProbeDisplay(), args.max_edge)
    except CaptureUnavailable as exc:
        print(f"no usable frame: {exc}")
        print(json.dumps(ladder.describe(), indent=2))
        return 1
    stats = frame_stats(img)
    print(
        f"rung={ladder.current} size={img.width}x{img.height} "
        f"mean_luma={stats.mean_luma:.1f} black={stats.black_fraction:.3f}"
    )
    print(json.dumps(ladder.describe(), indent=2))
    return 0


class _ProbeDisplay:
    """The primary display's geometry, for a one-off grab from the CLI.

    Read from Windows itself rather than from the engine's display list, so the
    probe still works when the engine's own geometry is what is being doubted.
    """

    def __init__(self) -> None:
        self.x = 0.0
        self.y = 0.0
        self.width_pt = 1920.0
        self.height_pt = 1080.0
        if sys.platform != "win32":
            return
        try:
            user32 = ctypes.WinDLL("user32")
            width = int(user32.GetSystemMetrics(0))
            height = int(user32.GetSystemMetrics(1))
        except Exception:
            return
        if width > 0 and height > 0:
            self.width_pt = float(width)
            self.height_pt = float(height)


def _cmd_elements(args: argparse.Namespace) -> int:
    """Render the numbered element vocabulary from a dumped tree."""
    from .structure.elements import ActionError, Snapshot, parse_action, summarise, tree_from_json

    if args.dump:
        from .structure.uia_win import UiaReader, UiaUnavailable

        try:
            summary = UiaReader().dump(args.dump, UiaReader().window(args.title) if args.title else None)
        except UiaUnavailable as exc:
            print(f"UI Automation is not available here: {exc}")
            return 1
        print(
            f"wrote {summary['elements']} elements to {summary['path']} "
            f"(skipped {summary['skipped']}, errors {summary['errors']})"
        )
        return 0
    if not args.from_json:
        print("nothing to read: give a dumped tree with --from-json, or read a live window with --dump")
        return 2
    try:
        payload = json.loads(Path(args.from_json).read_text(encoding="utf-8"))
        elements = tree_from_json(payload)
    except (OSError, json.JSONDecodeError, ActionError) as exc:
        print(f"could not read {args.from_json}: {exc}")
        return 1
    snapshot = Snapshot(elements, source=Path(args.from_json).name)
    print(snapshot.render(max_lines=args.max_lines))
    counts = summarise(elements)
    print(f"# {counts['elements']} elements, {counts['actionable']} actionable, token {snapshot.token}")
    if args.action:
        try:
            element = snapshot.resolve(parse_action(args.action), token=None if args.any_token else snapshot.token)
        except ActionError as exc:
            print(f"refused: {exc}")
            return 1
        print(f"would act on {element.eid or element.role}: {element.label()}")
    return 0


def _cmd_talk(args: argparse.Namespace) -> int:
    """The loop a person uses: hold the chord, speak, let go."""
    from .talk import run_talk

    return run_talk(language=args.language)


def _cmd_live(args: argparse.Namespace) -> int:
    """The whole loop. Without --listen it is a dry run: it plans, it never acts."""
    from .live import LiveSession
    from .voice.stream import ScriptedBackend, StreamingTranscriber

    painted: list[str] = []

    def show(model: object) -> None:
        phase = str(getattr(model, "phase", ""))
        if painted and painted[-1] == phase:
            return
        painted.append(phase)
        headline = str(getattr(model, "headline", lambda: "")())
        detail = str(getattr(model, "detail", lambda: "")())
        print(f"[pill] {phase}: {headline}" + (f" ({detail})" if detail else ""))

    def dry_runner(goal: str) -> dict[str, Any]:
        # A dry run must not touch the machine: it says what it would do.
        kind = route(goal)
        return {"ok": True, "summary": f"would {kind}: {goal}", "steps": 0, "dry_run": True}

    transcriber = StreamingTranscriber(ScriptedBackend(answers=[args.script] if args.script else []))
    live = LiveSession(transcriber=transcriber, run_goal=dry_runner, on_paint=show)

    if args.check:
        from .readiness import pieces

        for piece in pieces():
            print(piece.line())
        return 0
    if args.listen:
        from .readiness import missing

        gaps = missing()
        if gaps:
            print("the real loop cannot run here yet; missing:")
            for piece in gaps:
                print("  " + piece.line())
            print('a dry run needs none of these: drishti live --script "..."')
            return 1
        print("every piece is present; the real loop is wired in the next commit")
        return 0
    if not args.script:
        print('give --script "open chrome and search for the weather" for a dry run, --check, or --listen')
        return 2
    results = live.run_utterance(args.script)
    for result in results:
        print(f"  - {result.get('summary')}")
    for entry in live.intent_log:
        print(f"[gate] {entry['kind']} ({entry['confidence']}, {entry['language']}): {entry['reason']}")
    if args.log:
        import json as _json

        Path(args.log).write_text("\n".join(_json.dumps(entry) for entry in live.intent_log) + "\n", encoding="utf-8")
        print(f"intent log: {args.log}")
    print(f"dry run: {len(results)} task(s) planned, nothing was executed")
    return 0


def _cmd_browser(args: argparse.Namespace) -> int:
    """Read a page as elements, and act on one through the browser's own protocol."""
    from .browser.act import execute
    from .browser.cdp import BrowserUnavailable, CdpError, open_page
    from .structure.elements import ActionError, Snapshot, parse_action

    if not args.url:
        print("give --url (a page to open, or about:blank)")
        return 2
    try:
        chrome, page = open_page("about:blank", headless=not args.headed)
    except BrowserUnavailable as exc:
        print(f"no browser to drive: {exc}")
        return 1
    try:
        page.navigate(args.url)
        snapshot = Snapshot(page.elements(), source=args.url)
        print(snapshot.render(max_lines=args.max_lines))
        if args.action:
            result = execute(page, snapshot, parse_action(args.action), token=snapshot.token)
            print(f"did {result['did']} on {result['selector']} ({result['name']}) via {result.get('mode', '')}")
        if args.keep_open:
            print("the window stays open; press Ctrl-C to close it")
            try:
                while True:
                    time.sleep(0.5)
            except KeyboardInterrupt:
                pass
        return 0
    except (CdpError, ActionError) as exc:
        print(f"could not carry that out: {exc}")
        return 1
    finally:
        page.close()
        chrome.close()


def _cmd_engine(args: argparse.Namespace) -> int:
    """Run our own engine loop against a scripted scenario.

    This is how the new loop is tried before it is wired into the product: a JSON
    file names the task, the frames, and what the decider says for each frame. The
    trace it prints is the same trace a live run produces.
    """
    import json as _json

    from .engine.decide import parse
    from .engine.gate import Frame
    from .engine.loop import EngineLoop, Outcome

    if not args.scenario:
        print("give --scenario, a JSON file with task, frames and turns")
        return 2
    try:
        scenario = _json.loads(Path(args.scenario).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"could not read the scenario: {exc}")
        return 2

    frames = [
        Frame(
            width=int(raw.get("width", 1920)),
            height=int(raw.get("height", 1080)),
            meta={
                "windows": raw.get("windows", 1),
                **({"changed_rect": raw["changed_rect"]} if "changed_rect" in raw else {}),
            },
        )
        for raw in scenario.get("frames", [])
    ] or [Frame(width=1920, height=1080, meta={"windows": 1, "changed_rect": [0, 0, 1920, 1080]})]

    class Scripted:
        def __init__(self) -> None:
            self.index = 0

        def newest(self) -> Frame:
            frame = frames[min(self.index, len(frames) - 1)]
            self.index += 1
            return frame

    turns = [list(turn) for turn in scenario.get("turns", [])]
    executed: list[str] = []

    def decide(frame: Frame, task: str, said: Any, turn: Any = None) -> list[Any]:
        lines = turns.pop(0) if turns else ['done "script finished"']
        return [parsed for parsed in (parse(line) for line in lines) if parsed is not None]

    def execute(decision: Any) -> Outcome:
        executed.append(decision.summary())
        return Outcome(True, verified=True, detail="scripted")

    engine = EngineLoop(
        capture=Scripted(),
        decide=decide,
        execute=execute,
        max_steps=int(scenario.get("max_steps", 10)),
    )
    run = engine.run(str(scenario.get("task", "")))
    print(run.render())
    print(f"executed: {len(executed)}")
    return 0 if run.finished else 1


def _cmd_script(args: argparse.Namespace) -> int:
    """Write run.py beside a skill, so the second run is a program."""
    from .scripts import load_replay, write_script
    from .skills import SkillError, load_skill

    if not args.skill:
        print("give --skill, the folder of a skill with a replay.json")
        return 2
    try:
        skill = load_skill(Path(args.skill))
    except SkillError as exc:
        print(f"could not load that skill: {exc}")
        return 1
    replay = load_replay(skill)
    if replay is None:
        print(f"{skill.name} has no replay.json, so there is nothing to script")
        return 1
    try:
        path = write_script(skill, replay)
    except ValueError as exc:
        print(f"not scripted: {exc}")
        return 1
    print(f"wrote {path}")
    print(f"run it with: python {path} --url <page> --set <gap>=<value>")
    return 0


def _cmd_draft(args: argparse.Namespace) -> int:
    """Draft a skill from a page's own structure, and leave it as a draft."""
    from .browser.cdp import BrowserUnavailable, CdpError, open_page
    from .drafting import draft_skill, inspect
    from .skills import SkillError

    if not args.url or not args.name:
        print("give --url and --name")
        return 2
    try:
        chrome, page = open_page("about:blank", headless=not args.headed)
    except BrowserUnavailable as exc:
        print(f"no browser to read: {exc}")
        return 1
    try:
        page.navigate(args.url)
        found = inspect(page.elements(), app=args.app or args.url, source=args.url)
        print(found.render())
        skill = draft_skill(
            found,
            Path(args.root) / args.name,
            name=args.name,
            when=[part.strip() for part in (args.when or "").split(",") if part.strip()],
        )
        print(f"\ndrafted {skill.name} at {skill.path} (a draft: it runs in review)")
        return 0
    except (CdpError, SkillError) as exc:
        print(f"could not draft: {exc}")
        return 1
    finally:
        page.close()
        chrome.close()


def _cmd_media(args: argparse.Namespace) -> int:
    """What is playing, and the media keys that change it.

    `--dry` is the honest default for a machine without a player: it parses the
    instruction and prints the key it would press, and presses nothing. `--keys`
    sends the real media keys, which only works on Windows.
    """
    from .media import MediaRouter, WindowsSession, parse, press_count

    session = WindowsSession()
    state = session.now_playing()
    if not args.text:
        print(state.line())
        return 0

    command = parse(args.text)
    if command is None:
        print(f"not a media instruction: {args.text!r}")
        return 2

    if not args.keys:
        if command.action == "now":
            print(state.line())
            return 0
        if command.action == "play_track":
            where = f" in {command.app}" if command.app else ""
            print(f"would search{where} for {command.query!r}, then confirm from the session reader")
            return 0
        count = press_count(command.action, state)
        print(f"would press {command.action} {count} time(s) (nothing pressed: pass --keys to send it)")
        return 0

    from .media import WindowsTransport

    router = MediaRouter(WindowsTransport(), session)
    result = router.run(command)
    print(result.said)
    return 0 if result.ok else 1


def _cmd_client(args: argparse.Namespace) -> int:
    """Run our client against a brain: the executable a person launches."""
    from .client.app import Client
    from .client.dispatch import Dispatcher

    actor = None
    if args.desktop:
        from .actor import DesktopActor

        try:
            actor = DesktopActor()
        except RuntimeError as exc:
            print(f"cannot drive this desktop: {exc}")
            return 1
    dispatcher = Dispatcher(actor=actor, mode=args.mode)
    client = Client(
        args.url,
        mode=args.mode,
        dispatcher=dispatcher,
        seconds=args.seconds,
        utterance=args.utterance,
        exit_when_done=args.exit_when_done,
        approve=not args.ask,
        frames=args.frames,
    )
    try:
        report = asyncio.run(client.run())
    except Exception as exc:
        print(f"the session ended early: {type(exc).__name__}: {exc}")
        return 1
    if args.json:
        print(
            json.dumps(
                {
                    "url": report.url,
                    "session": report.session,
                    "modes": client.modes(),
                    "capabilities": client.capabilities(),
                    "commands": report.commands,
                    "said": report.said,
                    "tasks": report.tasks,
                    "errors": report.errors,
                    "closed": report.closed,
                },
                ensure_ascii=False,
            )
        )
        return 0
    _print_client_report(report, client)
    return 0 if not report.refused else 1


def _print_client_report(report: Any, client: Any) -> None:
    offered = ", ".join(client.modes())
    print(f"connected to {report.url}")
    print(f"offering modes: {offered or 'none'}")
    if report.commands:
        print(f"lines carried out: {len(report.commands)}")
        for command in report.commands:
            mark = "ok" if command["ok"] else "refused"
            print(f"  {mark}: {command['line']} -> {command['did'] or command['error']}")
    if report.tasks:
        print("tasks:")
        for task in report.tasks:
            print(f"  {task.get('state')}: {task.get('title')}")
    for error in report.errors:
        print(f"the brain reported: {error}")
    print(f"session closed: {report.closed or 'still open'}")


def _cmd_record(args: argparse.Namespace) -> int:
    """Turn a captured event log into replay.json for a skill folder."""
    from .recorder import record_events, resolver_from_elements
    from .record import RecordError
    from .structure.elements import ActionError, tree_from_json

    if not args.events:
        print("give --events (a captured log) and --folder (the skill folder to write)")
        return 2
    if not args.folder:
        print("give --folder: replay.json is written into a skill folder")
        return 2
    resolve = None
    if args.tree:
        try:
            elements = tree_from_json(json.loads(Path(args.tree).read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError, ActionError) as exc:
            print(f"could not read {args.tree}: {exc}")
            return 1
        resolve = resolver_from_elements(elements)
    try:
        events = json.loads(Path(args.events).read_text(encoding="utf-8"))
        recorder = record_events(
            events if isinstance(events, list) else list(events.get("events", [])),
            name=args.name or Path(args.folder).name,
            resolve=resolve,
            when=tuple(w.strip() for w in args.when.split(",") if w.strip()),
            app=args.app,
        )
        path = recorder.save(args.folder)
    except (OSError, json.JSONDecodeError, RecordError) as exc:
        print(f"could not record: {exc}")
        return 1
    print(f"wrote {path} with {len(recorder.recording.steps)} step(s)")
    for note in recorder.notes:
        print(f"  note: {note}")
    return 0


def _cmd_first_run(args: argparse.Namespace) -> int:
    """Check every piece the client needs, and install what can be installed."""
    from .firstrun import report, run

    result = run(fix=args.fix)
    print(report(result))
    return 0 if result["ready"] or not args.fix else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="drishti", description=f"{APP_NAME} {__version__}: a local screen-and-voice agent"
    )
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    make = sub.add_parser("make", help="build a document, deck, image or video file")
    make.add_argument("instruction")
    make.add_argument("--out", default=".")
    make.add_argument("--format", default=None, choices=["pptx", "docx", "png", "gif", "mp4", "md", "txt", "csv"])
    make.set_defaults(func=_cmd_make)

    do = sub.add_parser("do", help="carry out one or several instructions in order")
    do.add_argument("instruction")
    do.add_argument("--out", default=".")
    do.add_argument("--no-split", action="store_true")
    do.add_argument("--skills", default="skills", help="folder of skills to match first")
    do.set_defaults(func=_cmd_do)

    free = sub.add_parser("free-models", help="the OpenRouter free models that can see a screen")
    free.set_defaults(func=_cmd_free_models)

    doctor = sub.add_parser("doctor", help="check this machine")
    doctor.set_defaults(func=_cmd_doctor)

    status = sub.add_parser("status", help="which layer serves each piece: ours or the vendored one")
    status.add_argument("--engine", default="")
    serve = sub.add_parser("serve", help="run the brain the Windows client talks to")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--provider", default="ollama:qwen3-vl:8b")
    serve.add_argument("--decider", default="jev")
    status.set_defaults(func=_cmd_status)
    serve.set_defaults(func=_cmd_serve)

    skills = sub.add_parser("skills", help="list skills, match one to a request, or import one")
    skills.add_argument("--import-from", dest="import_from", default="", help="a skill folder to import")
    skills.add_argument("--overwrite", action="store_true", help="replace an existing skill of the same name")
    skills.add_argument("request", nargs="?", default="")
    skills.add_argument("--root", default="skills")
    skills.set_defaults(func=_cmd_skills)

    indicator = sub.add_parser("indicator", help="show the floating listening indicator")
    indicator.add_argument("--seconds", type=float, default=1.2)
    indicator.add_argument("--state", default="", help="hold one state instead of walking through them")
    indicator.add_argument("--headless", action="store_true")
    indicator.add_argument("--preview", default="", help="write the design preview image to this path and exit")
    indicator.add_argument("--scale", type=float, default=1.5, help="preview scale")
    indicator.set_defaults(func=_cmd_indicator)

    models = sub.add_parser("models", help="print the free model ids as json")
    models.set_defaults(func=_cmd_models)

    elements = sub.add_parser("elements", help="render the numbered element vocabulary from a dumped tree")
    elements.add_argument("--from-json", default="")
    elements.add_argument("--dump", default="", help="read the live Windows UI tree into this JSON file")
    elements.add_argument(
        "--title", default="", help="window whose title contains this text (default: the foreground window)"
    )
    elements.add_argument("--max-lines", type=int, default=80)
    elements.add_argument("--action", default="", help='check one action against the tree, e.g. "click(2)"')
    elements.add_argument("--any-token", action="store_true", help="skip the snapshot-token check")
    elements.set_defaults(func=_cmd_elements)

    first = sub.add_parser("first-run", help="check every piece, and install what can be installed")
    first.add_argument("--fix", action="store_true", help="run the install commands for what is missing")
    first.set_defaults(func=_cmd_first_run)

    client = sub.add_parser("client", help="run our client against a brain")
    client.add_argument("--url", default="ws://127.0.0.1:8765/v1/session")
    client.add_argument("--mode", default="dry-run", choices=["dry-run", "drive"])
    client.add_argument("--utterance", default="", help="say this once the session opens")
    client.add_argument("--seconds", type=float, default=30.0, help="how long to stay connected")
    client.add_argument("--exit-when-done", action="store_true", help="leave when the last task finishes")
    client.add_argument("--desktop", action="store_true", help="carry lines out on this machine's desktop")
    client.add_argument("--ask", action="store_true", help="refuse confirmations instead of answering yes")
    client.add_argument(
        "--frames", default="",
        help="send this image as the screen, for a machine with no capture backend (a debugging aid)",
    )
    client.add_argument("--json", action="store_true")
    client.set_defaults(func=_cmd_client)

    record = sub.add_parser("record", help="turn a captured event log into a skill's replay.json")
    record.add_argument("--events", default="")
    record.add_argument("--folder", default="")
    record.add_argument("--tree", default="", help="a captured element tree, so clicks are named not pointed")
    record.add_argument("--name", default="")
    record.add_argument("--when", default="")
    record.add_argument("--app", default="")
    record.set_defaults(func=_cmd_record)

    browser = sub.add_parser("browser", help="read a page as elements and act on one through CDP")
    browser.add_argument("--url", default="")
    browser.add_argument("--action", default="", help='an action to carry out, e.g. "click(3)"')
    browser.add_argument("--max-lines", type=int, default=40)
    browser.add_argument("--headed", action="store_true", help="show the browser window instead of running headless")
    browser.add_argument("--keep-open", action="store_true", help="leave the window open until Ctrl-C")
    browser.set_defaults(func=_cmd_browser)

    engine = sub.add_parser("engine", help="run our own engine loop against a scripted scenario")
    engine.add_argument("--scenario", default="", help="a JSON file with task, frames and turns")
    engine.set_defaults(func=_cmd_engine)

    script = sub.add_parser("script", help="write run.py beside a skill, from its replay")
    script.add_argument("--skill", default="", help="the skill folder")
    script.set_defaults(func=_cmd_script)

    draft = sub.add_parser("draft", help="draft a skill by reading a page's structure")
    draft.add_argument("--url", default="", help="the page to read")
    draft.add_argument("--name", default="", help="the skill name, lower case with dashes")
    draft.add_argument("--when", default="", help="comma separated trigger phrases")
    draft.add_argument("--app", default="", help="what to call this app in the draft")
    draft.add_argument("--root", default="skills")
    draft.add_argument("--headed", action="store_true")
    draft.set_defaults(func=_cmd_draft)

    media = sub.add_parser("media", help="what is playing, and the keys that change it")
    media.add_argument("text", nargs="?", default="", help='an instruction, e.g. "pause chey"')
    media.add_argument("--keys", action="store_true", help="send the real media keys (Windows only)")
    media.set_defaults(func=_cmd_media)

    live = sub.add_parser("live", help="run the whole loop; a dry run unless --listen")
    live.add_argument("--script", default="", help="a transcript to plan from, for a dry run")
    live.add_argument("--listen", action="store_true", help="use the real microphone and the real runner")
    live.add_argument("--check", action="store_true", help="report which pieces this machine has")
    live.add_argument("--log", default="", help="write the intent log (one JSON object per utterance) here")
    live.set_defaults(func=_cmd_live)

    talk = sub.add_parser("talk", help="hold Ctrl+Alt+Space to talk, let go to act")
    talk.add_argument("--language", default="", help="the language to transcribe, when the backend needs telling")
    talk.set_defaults(func=_cmd_talk)

    probe = sub.add_parser("capture-probe", help="report the screen capture ladder, optionally grabbing one frame")
    probe.add_argument("--grab", action="store_true")
    probe.add_argument("--max-edge", type=int, default=1280)
    probe.set_defaults(func=_cmd_capture_probe)
    return parser


def safe_console() -> None:
    """Make the console able to print any character the product reads.

    Windows consoles default to cp1252, and a window whose accessibility name
    carries U+200E (a left-to-right mark, which real apps put in their names) kills
    `drishti elements` with UnicodeEncodeError while it is printing the tree it has
    already read. That crash happens in his own terminal, not only in CI, so the
    fix is here: UTF-8 where the stream allows it, replacement characters where it
    does not. A name is data; losing one character of it beats losing the command.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError, UnicodeError):
            try:
                reconfigure(errors="replace")
            except (ValueError, OSError, UnicodeError):
                pass


def main(argv: list[str] | None = None) -> int:
    safe_console()
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
