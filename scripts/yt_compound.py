"""Two compound requests, run with a client that stays until the queue is empty.

The earlier five-task run closed the client the moment the first command landed,
so whatever the queue did after that was unobserved. This harness behaves like a
real client instead: it keeps streaming frames, keeps the socket open, and watches
the task queue until every task the utterance split into has ended, or the budget
runs out. It records a timeline, so a line can be attributed to the task that was
active when it was posted, and it reports how long each task took.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import benchmark_desktop as bd  # noqa: E402
import screen_states as ss  # noqa: E402
import yt_states as yt  # noqa: E402

CASES = [
    ("new-tab-search", "search", "open a new tab and search for telugu melody songs"),
    ("search-half", "search", "search for telugu melody songs"),
    ("save-to-playlist", "watch-paused", "save this song to a playlist"),
]

TERMINAL = {"done", "stopped", "failed", "error"}
EVIDENCE: Path | None = None


def run_case(task: str, screen: str, instruction: str, url: str, budget: float, frame_every: float) -> dict[str, Any]:
    img, elements, w, h = yt.load(screen)

    async def go() -> dict[str, Any]:
        client = ss.ScreenHarness(url, mode="background", size=(w, h), actor=ss.Actor(), approve=False, target_app="Chrome")
        await client.open()
        timeline: list[dict[str, Any]] = []
        try:
            await client.send("client.state", {"frontmost_app": "Chrome"})
            seq = await client.frame(yt._jpeg(img))
            await client.send(
                "ax.elements",
                {"table": f"{task}-{seq}", "frame_seq": seq, "frame": [w, h], "elements": elements},
            )
            started = time.perf_counter()
            await client.say(instruction)
            seen_cmds = 0
            seen_tasks = 0
            seen_errors = 0
            next_frame = time.perf_counter() + frame_every
            deadline = started + budget
            settled_at: float | None = None
            while time.perf_counter() < deadline:
                await client.pump(seconds=0.25)
                now = time.perf_counter()
                for cmd in client.result.commands[seen_cmds:]:
                    timeline.append({"t": round(now - started, 2), "kind": "cmd", "line": cmd.get("line", "")})
                seen_cmds = len(client.result.commands)
                for row in client.result.tasks[seen_tasks:]:
                    timeline.append(
                        {"t": round(now - started, 2), "kind": "task", "title": row.get("title"), "state": row.get("state")}
                    )
                seen_tasks = len(client.result.tasks)
                for err in client.result.errors[seen_errors:]:
                    timeline.append({"t": round(now - started, 2), "kind": "error", "message": str(err.get("message", ""))[:200]})
                seen_errors = len(client.result.errors)
                latest: dict[str, str] = {}
                for row in client.result.tasks:
                    latest[str(row.get("title"))] = str(row.get("state"))
                if latest and all(state in TERMINAL for state in latest.values()):
                    # Every task this utterance split into has ended: give the
                    # client one more beat, then stop watching.
                    if settled_at is None:
                        settled_at = now
                    elif now - settled_at > 1.0:
                        break
                else:
                    settled_at = None
                if now >= next_frame:
                    seq = await client.frame(yt._jpeg(img))
                    await client.send(
                        "ax.elements",
                        {"table": f"{task}-{seq}", "frame_seq": seq, "frame": [w, h], "elements": elements},
                    )
                    next_frame = now + frame_every
            elapsed = time.perf_counter() - started
            await client.pump(seconds=0.4)
            for cmd in client.result.commands[seen_cmds:]:
                timeline.append({"t": round(time.perf_counter() - started, 2), "kind": "cmd", "line": cmd.get("line", "")})
            for row in client.result.tasks[seen_tasks:]:
                timeline.append(
                    {
                        "t": round(time.perf_counter() - started, 2),
                        "kind": "task",
                        "title": row.get("title"),
                        "state": row.get("state"),
                    }
                )
            # Per task: when it became active, when it ended, how long it ran.
            spans: dict[str, dict[str, Any]] = {}
            for row in timeline:
                if row["kind"] != "task":
                    continue
                entry = spans.setdefault(str(row["title"]), {"states": []})
                entry["states"].append((row["t"], row["state"]))
                if row["state"] == "active":
                    entry.setdefault("active_at", row["t"])
                if row["state"] in TERMINAL:
                    entry.setdefault("ended_at", row["t"])
            for _title, entry in spans.items():
                if "active_at" in entry and "ended_at" in entry:
                    entry["ran_s"] = round(entry["ended_at"] - entry["active_at"], 2)
            return {
                "case": task,
                "instruction": instruction,
                "commands": [c.get("line", "") for c in client.result.commands],
                "errors": client.result.errors,
                "said": client.result.said,
                "tasks": [(t.get("title"), t.get("state")) for t in client.result.tasks],
                "spans": spans,
                "timeline": timeline,
                "elapsed_s": round(elapsed, 2),
            }
        finally:
            await client.close()

    return asyncio.run(go())


def main(argv: list[str] | None = None) -> int:
    global EVIDENCE
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", required=True)
    parser.add_argument("--budget", type=float, default=150.0, help="seconds to watch one case")
    parser.add_argument("--frame-every", type=float, default=0.8)
    parser.add_argument("--only", default="")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    EVIDENCE = args.out.parent / (args.out.stem + ".evidence")
    EVIDENCE.mkdir(parents=True, exist_ok=True)

    wanted = {part.strip() for part in args.only.split(",") if part.strip()}
    cases = [c for c in CASES if not wanted or c[0] in wanted]

    rows = []
    with bd.tempfile.TemporaryDirectory(prefix="drishti-compound-") as temporary:
        folder = Path(temporary)
        log_path = folder / "server.log"
        with log_path.open("wb") as log:
            proc = bd.subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "drishti",
                    "serve",
                    "--port",
                    "0",
                    "--provider",
                    args.provider,
                    "--decider",
                    "none",
                    "--runs-dir",
                    str(folder / "runs"),
                ],
                cwd=folder,
                env=ss.runnable_env(folder),
                stdin=bd.subprocess.DEVNULL,
                stdout=log,
                stderr=bd.subprocess.STDOUT,
            )
            try:
                url = bd.wait_for_url(proc, log_path)
                for task, screen, instruction in cases:
                    row = run_case(task, screen, instruction, url, args.budget, args.frame_every)
                    rows.append(row)
                    print(f"== {task}: {row['elapsed_s']}s")
                    for entry in row["timeline"]:
                        if entry["kind"] == "cmd":
                            print(f"   {entry['t']:>7.2f}s  line  {entry['line']}")
                        elif entry["kind"] == "task":
                            print(f"   {entry['t']:>7.2f}s  task  {entry['state']:<8} {entry['title']}")
                        else:
                            print(f"   {entry['t']:>7.2f}s  error {entry['message']}")
                    print(f"   spans: {json.dumps(row['spans'])}", flush=True)
                turns = ss.trace(folder)
                (EVIDENCE / "server.log").write_text(
                    log_path.read_text(encoding="utf-8", errors="replace"), encoding="utf-8"
                )
                if (folder / "trace.jsonl").exists():
                    (EVIDENCE / "trace.jsonl").write_text(
                        (folder / "trace.jsonl").read_text(encoding="utf-8", errors="replace"), encoding="utf-8"
                    )
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except bd.subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)

    report = {
        "utc": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "provider": args.provider,
        "source_commit": bd.git_metadata("rev-parse", "HEAD"),
        "budget_s": args.budget,
        "tokens": {
            "input": sum(t.get("input_tokens") or 0 for t in turns),
            "output": sum(t.get("output_tokens") or 0 for t in turns),
            "model_calls": len(turns),
            "paced_ms": round(sum(t.get("paced_ms") or 0 for t in turns)),
        },
        "turns": turns,
        "cases": rows,
    }
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"\n{args.provider}: {report['tokens']}", flush=True)
    print(f"report: {args.out}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
