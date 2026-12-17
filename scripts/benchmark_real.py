"""The same 20 private desktop tasks, driven by a real free model.

This is the repo's own benchmark (scripts/benchmark_desktop.py) with the
scripted provider replaced by a real one. The fixture, the scoring, the
refusal rules and the harness are imported from that script unchanged. What
differs:

* `--provider` names a real vendor spec instead of `fake:`.
* the model's own key/base URL reach the served brain (the stock script
  deliberately scrubs every model key).
* the pump window is longer, because a real model takes seconds per turn.
* `--runs-dir` is on, so the brain's private JSONL keeps each turn's raw reply,
  token counts and time-to-first-token.

Nothing here is meant to be pushed; it is a measurement harness.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import benchmark_desktop as bd  # noqa: E402

ROOT = bd.ROOT
HOOK = ROOT / "bench_hook"

PROVIDER = ""
DECIDER = "none"
EVIDENCE = None
PUMP_SECONDS = 120.0
DROP_IMAGES = "0"
CONFIG_EXTRA = ""


def runnable_env(folder: Path, reply: str) -> dict[str, str]:
    env = bd.runnable_env(folder, reply)
    env.pop("DRISHTI_FAKE_SCRIPT_FILE", None)
    # The names the brain reads a key from, by vendor (config.py: `"groq": ["GROQ_API_KEY"]`
    # and its neighbours). A vendor missing from this list is served a brain with no key,
    # which produces a run of zero model calls that reads like a product result.
    for name in (
        "OPENAI_COMPATIBLE_API_KEY",
        "OPENROUTER_API_KEY",
        "GROQ_API_KEY",
        "GEMINI_API_KEY",
        "GOOGLE_API_KEY",
    ):
        if os.environ.get(name):
            env[name] = os.environ[name]
    for name in (
        "DRISHTI_OPENAI_COMPATIBLE_BASE_URL",
        "DRISHTI_OPENROUTER_BASE_URL",
        "DRISHTI_GEMINI_BASE_URL",
        "DRISHTI_MAX_TURNS",
        "DRISHTI_MAX_SECONDS",
    ):
        if os.environ.get(name):
            env[name] = os.environ[name]
    env["DRISHTI_BENCH_DROP_IMAGES"] = DROP_IMAGES
    for name in ("DRISHTI_BENCH_TPM", "DRISHTI_BENCH_RPM", "DRISHTI_BENCH_RATE_FILE"):
        if os.environ.get(name):
            env[name] = os.environ[name]
    env["DRISHTI_BENCH_TRACE"] = str(folder / "trace.jsonl")
    env["PYTHONPATH"] = os.pathsep.join([str(ROOT / "src"), str(HOOK)])
    # XDG_CONFIG_HOME is this case's temp folder, so the trusted user config
    # the brain reads is the one written here.
    config = folder / "drishti" / "config.toml"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(CONFIG_EXTRA, encoding="utf-8")
    return env


async def drive(url: str, case: dict[str, Any], fixture: Any, text: str, pump_seconds: float) -> tuple[Any, float, float]:
    mode = "background" if case.get("app") else "dry-run"
    client = bd.DesktopHarness(url, mode=mode, app=case.get("app", ""), fixture=fixture, followup=case.get("followup"))
    await client.open()
    try:
        if app := fixture.state["app"]:
            state: dict[str, Any] = {"frontmost_app": app}
            if app == "Notepad":
                state["ax_focus"] = {"role": "AXTextField", "title": "Scratch draft (fixture)"}
            await client.send("client.state", state)
        await client.frame()
        expected = len(case.get("titles", [text]))
        start = time.perf_counter()
        await client.say(text)
        await client.pump(
            seconds=pump_seconds,
            stop_when=lambda r: (
                len(tasks := bd.final_tasks(r.tasks)) >= expected and all(t["state"] in bd.TERMINAL for t in tasks)
            ),
        )
        finish = time.perf_counter()
        await client.pump(seconds=0.18)
        return client.result, start, finish
    finally:
        await client.close()


def turns_from_runs(folder: Path) -> list[dict[str, Any]]:
    """Every model call this case made: raw reply, tokens, timings, prompt."""
    rows: list[dict[str, Any]] = []
    trace = folder / "trace.jsonl"
    if not trace.exists():
        return rows
    for line in trace.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        rec.pop("at", None)
        rows.append(rec)
    return rows


def run_case(case: dict[str, Any], pump_seconds: float) -> dict[str, Any]:
    base = {key: case[key] for key in ("id", "measure", "route")}
    with bd.tempfile.TemporaryDirectory(prefix="drishti-real-") as temporary:
        folder = Path(temporary)
        fixture = bd.DesktopFixture(folder, case)
        source = folder / "bench_source.py"
        source.write_bytes(bd.SOURCE.encode())
        text = case["request"].replace("{source}", str(source))
        env = runnable_env(folder, case.get("reply", 'done "No scripted action"'))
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
                    PROVIDER,
                    "--decider",
                    DECIDER,
                    "--runs-dir",
                    str(folder / "runs"),
                ],
                cwd=folder,
                env=env,
                stdin=bd.subprocess.DEVNULL,
                stdout=log,
                stderr=bd.subprocess.STDOUT,
            )
            try:
                url = bd.wait_for_url(proc, log_path)
                result, started, finish = asyncio.run(drive(url, case, fixture, text, pump_seconds))
                score = bd.evaluate(case, folder, text, result, fixture.observe())
                score["fixture_confirmation_requests"] = fixture.confirmations
                score["request_to_first_fixture_action_ms"] = (
                    round((fixture.first_action_at - started) * 1000, 3) if fixture.first_action_at else None
                )
                score["request_to_terminal_observation_ms"] = round((finish - started) * 1000, 3)
                score["turns"] = turns_from_runs(folder)
                score["input_tokens"] = sum(t.get("input_tokens") or 0 for t in score["turns"])
                score["output_tokens"] = sum(t.get("output_tokens") or 0 for t in score["turns"])
                score["model_calls"] = sum(1 for t in score["turns"] if "reply" in t)
                score["server_log_tail"] = log_path.read_text(encoding="utf-8", errors="replace")[-2500:]
                if EVIDENCE is not None:
                    EVIDENCE.mkdir(parents=True, exist_ok=True)
                    trace = folder / "trace.jsonl"
                    if trace.exists():
                        (EVIDENCE / f"{case['id']}.trace.jsonl").write_text(
                            trace.read_text(encoding="utf-8", errors="replace"), encoding="utf-8"
                        )
                    (EVIDENCE / f"{case['id']}.server.log").write_text(
                        log_path.read_text(encoding="utf-8", errors="replace"), encoding="utf-8"
                    )
                return {**base, **score}
            except Exception as exc:
                return {
                    **base,
                    "passed": False,
                    "infrastructure_error": True,
                    "issues": [f"{type(exc).__name__}: {exc}"],
                    "turns": turns_from_runs(folder),
                    "server_log_tail": (log_path.read_text(encoding="utf-8", errors="replace")[-2500:]),
                }
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except bd.subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)


def main(argv: list[str] | None = None) -> int:
    global PROVIDER, DROP_IMAGES, CONFIG_EXTRA, PUMP_SECONDS, EVIDENCE, DECIDER
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", required=True, help="real provider spec, e.g. openai-compatible:openai/gpt-oss-120b")
    parser.add_argument("--only", default="", help="comma-separated case ids to run")
    parser.add_argument("--pump-seconds", type=float, default=120.0)
    parser.add_argument("--drop-images", action="store_true", help="the model takes text only")
    parser.add_argument("--config-extra", default="", help="TOML lines for the brain's trusted config")
    parser.add_argument("--case-gap", type=float, default=0.0, help="seconds to idle between cases (free-tier pacing)")
    parser.add_argument("--decider", default="none", help="safety decider spec (none | local | vendor:model)")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    PROVIDER = args.provider
    DECIDER = args.decider
    PUMP_SECONDS = args.pump_seconds
    DROP_IMAGES = "1" if args.drop_images else "0"
    CONFIG_EXTRA = args.config_extra
    EVIDENCE = args.out.parent / (args.out.stem + ".evidence")

    digest, cases = bd.load_cases()
    wanted = {part.strip() for part in args.only.split(",") if part.strip()}
    if wanted:
        cases = [case for case in cases if case["id"] in wanted]
    rows = []
    for index, case in enumerate(cases):
        if index and args.case_gap:
            time.sleep(args.case_gap)
        row = run_case(case, args.pump_seconds)
        for _ in range(2):
            if not row.get("infrastructure_error"):
                break
            print("  retrying after infrastructure error: " + str(row.get("issues")), flush=True)
            time.sleep(2.0)
            row = run_case(case, args.pump_seconds)
        rows.append(row)
        print(("PASS " if row["passed"] else "FAIL ") + f"{row['id']}: {row['measure']}", flush=True)
        for issue in row.get("issues", []):
            print("  " + issue, flush=True)
    totals = bd.summary(rows)
    tokens = {
        "input": sum(row.get("input_tokens") or 0 for row in rows),
        "output": sum(row.get("output_tokens") or 0 for row in rows),
        "model_calls": sum(row.get("model_calls") or 0 for row in rows),
    }
    report = {
        "utc": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "provider": args.provider,
        "decider": args.decider,
        "drop_images": bool(args.drop_images),
        "config_extra": args.config_extra,
        "case_gap_seconds": args.case_gap,
        "tpm_pacing": os.environ.get("DRISHTI_BENCH_TPM", ""),
        "source_commit": bd.git_metadata("rev-parse", "HEAD"),
        "fixture_sha256": digest,
        "summary": totals,
        "tokens": tokens,
        "cases": rows,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("\n" + args.provider + ": " + json.dumps(totals), flush=True)
    print("tokens: " + json.dumps(tokens), flush=True)
    print(f"report: {args.out}", flush=True)
    return int(totals["passed"] != totals["total"])


if __name__ == "__main__":
    raise SystemExit(main())
