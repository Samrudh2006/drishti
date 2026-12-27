"""Crash-aware Windows pytest shards. Run 'manifest', 'run', then 'aggregate'."""
from __future__ import annotations

import argparse
import codecs
import faulthandler
import json
import os
import re
import signal
import subprocess
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import IO, Any

from split_suite import ROOT, every_test_file, split

SCHEMA = 1
PRIMARY_FATAL_CODES = {0x80000003, 0xC0000005, 0xC000001D, 0xC0000094, 0xC0000096, 0xC00000FD, 0xC0000409}
PRIMARY_FATAL_TEXT = re.compile(r"^(?:Windows fatal exception:|Fatal Python error:)", re.MULTILINE)
DEFAULT_PROOF = "tests/test_element_helper_windows.py"
_FATAL: IO[str] | None = None


def _run_key() -> dict[str, str]:
    return {k: os.environ.get(k, "") for k in ("GITHUB_SHA", "GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT")}


def _read_events(path: Path) -> tuple[list[dict[str, Any]], list[str]]:
    events: list[dict[str, Any]] = []
    issues: list[str] = []
    if not path.exists():
        return [], ["journal missing"]
    with path.open(encoding="utf-8") as stream:
        for number, line in enumerate(stream, 1):
            try:
                item = json.loads(line)
                if not isinstance(item, dict) or not isinstance(item.get("event"), str):
                    raise ValueError("record is not an event")
                if item.get("sequence") != number:
                    raise ValueError("unexpected sequence")
                events.append(item)
            except ValueError as exc:
                issues.append(f"journal record {number}: {exc}")
    if len({e.get("pid") for e in events}) > 1:
        issues.append("journal contains more than one primary process")
    return events, issues


def incident_lines(fatal: str) -> list[str]:
    """The native exceptions a run printed, in order, once each.

    A run can print one of these and keep going: on 6ed728e2 the process printed
    `Windows fatal exception: code 0x80000003`, then ran 36 more tests and ended in
    pytest. Calling that an abort says the suite measured nothing when it measured
    everything, which is its own kind of false report. The line is kept and printed so a
    completed run is never read as one that had no incident - the label has to say what
    happened, not which word is loudest.
    """
    return list(dict.fromkeys(line.strip() for line in fatal.splitlines() if PRIMARY_FATAL_TEXT.match(line)))


def classify(returncode: int, after_pytest: int | None, fatal: str, *, windows: bool) -> tuple[str, int | None]:
    """Never infer a clean run from absence of a native stack.

    `completed_with_incident` is a run that returned from pytest - the journal says what
    pytest returned and the process exited with the same code - and printed a native
    exception on the way. It is not an abort: the session reached its end and its results
    are real. A printed exception with no returning pytest, or a native exit code, is an
    abort as before.
    """
    native_code = windows and (returncode & 0xFFFFFFFF) in PRIMARY_FATAL_CODES
    native_signal = not windows and returncode in {-signal.SIGABRT, -signal.SIGSEGV, -signal.SIGILL}
    printed = bool(PRIMARY_FATAL_TEXT.search(fatal))
    completed = after_pytest is not None and returncode == after_pytest and returncode in {0, 1, 2, 3, 4, 5, 6}
    if (printed or native_code or native_signal) and not completed:
        return "primary_abort", 1
    if not completed:
        return "incomplete", None
    if printed or native_code or native_signal:
        return "completed_with_incident", 0
    return ("passed" if returncode == 0 else "pytest_failed"), 0


def _child(args: list[str]) -> int:
    # This handle is not inherited by helpers and must remain open through atexit.
    # Pytest's own handler is disabled because it restores/disables its FD before atexit.
    global _FATAL
    _FATAL = Path(os.environ["DRISHTI_SHARD_FATAL"]).open("w", encoding="utf-8")
    os.set_inheritable(_FATAL.fileno(), False)
    faulthandler.enable(file=_FATAL, all_threads=True)
    import pytest

    from tests import ci_shard_journal as journal

    journal.record("begin")
    code = int(pytest.main([
        "-p", "no:faulthandler", "-p", "tests.ci_comtypes", *args,
    ], plugins=[journal]))
    journal.record("pytest_returned", exit_code=code)
    return code


def _events_summary(events: list[dict[str, Any]], *, manifest: bool) -> tuple[dict[str, Any], list[str]]:
    collect = [e["nodeids"] for e in events if e["event"] == "collected"]
    collected = collect[0] if len(collect) == 1 else []
    issues: list[str] = []
    if len(collect) != 1 or not collected or len(set(collected)) != len(collected):
        issues.append("missing, empty, or non-unique collection")
    starts = [e["nodeid"] for e in events if e["event"] == "start"]
    phases = [e for e in events if e["event"] == "phase"]
    outcomes: dict[str, dict[str, str]] = defaultdict(dict)
    for event in phases:
        nodeid, phase = event["nodeid"], event["phase"]
        if phase in outcomes[nodeid]:
            issues.append(f"duplicate phase: {nodeid} ({phase})")
        outcomes[nodeid][phase] = event["outcome"]
    if manifest:
        if starts or phases:
            issues.append("collect-only unexpectedly executed tests")
    elif Counter(starts) != Counter(collected) or set(outcomes) != set(collected):
        issues.append("started and reported tests do not match collection")
    for nodeid, phase in outcomes.items():
        expected = {"setup", "teardown"} | ({"call"} if phase.get("setup") == "passed" else set())
        if expected != phase.keys():
            issues.append(f"incomplete test phases: {nodeid}")
    failures = [e for e in events if e["event"] in {"phase", "collection_issue"} and e["outcome"] == "failed"]
    marked = [e for e in phases if e["outcome"] == "skipped" or e.get("expected") is not None]
    marked_ids = {e["nodeid"] for e in marked}
    passed_native = [n for n, p in outcomes.items()
                     if p == {"setup": "passed", "call": "passed", "teardown": "passed"}
                     and n not in marked_ids]
    finished = [n for n, p in outcomes.items() if "teardown" in p]
    not_reached = [] if manifest else sorted(set(collected) - set(starts))
    latest = next((e for e in reversed(events) if e["event"] in {"start", "phase"}), None)
    return {"collected": collected, "started_count": len(starts), "finished_count": len(finished),
            "failures": failures, "skips_and_expected": marked, "passed_native": passed_native,
            "not_reached": not_reached, "last_activity": latest}, issues


def probe_wiring(evidence: Path, env: dict[str, str]) -> list[str]:
    """The collection probe's arguments when it is asked for, and where its lines land.

    Off by default: unset means no plugin, no file, no cost, and a normal run is the run
    it was. `DRISHTI_GC_PROBE=1` in the workflow is the whole of the wiring on that side;
    this function adds the plugin and points its journal at the evidence directory the
    workflow already uploads, so a diagnostic run needs no new artifact.

    Why it exists: the abort is a collection that faults while it finalises something, and
    four fixes removed the *place* a thread was created instead, so the abort moved each
    time. This runs the collection with the finalisers deferred and writes the types it
    caught before they run, which is the one measurement that names the object.
    """
    if not os.environ.get("DRISHTI_GC_PROBE"):
        return []
    env["DRISHTI_GC_PROBE"] = "1"
    env["DRISHTI_GC_PROBE_FILE"] = str(evidence / "gc-probe.jsonl")
    return ["-p", "tests.ci_gc_probe"]


def death_record(evidence: Path, exit_code: int) -> dict[str, Any]:
    """What the machine itself said when the shard process died.

    The abort has no faulthandler record and no failing test: the journal stops mid-test and
    the process is simply gone (three runs, three different shards and tests). A rerun cannot
    name that, and neither can the exit code alone - a native fault, an out-of-memory kill and
    a job-object termination all arrive as a number. The Windows event log records the reason
    at the moment it happens, so this asks for the entries around the death and keeps them in
    the artifact the workflow already uploads.
    """
    said: dict[str, Any] = {"exit_code": exit_code, "windows_hex": f"0x{exit_code & 0xFFFFFFFF:08x}"}
    # The breadcrumb is read here, before the file is written, because the record is the
    # thing a merge-blocking report shows. It used to be added by the caller after
    # death.json had already been written, so the file carried the crash code and the
    # machine's noise and none of the one line that names the call: shard 4 at 81c19a50
    # died inside GetChildren and death.json did not say so.
    crumb = evidence / "uia-breadcrumb.log"
    try:
        lines = [
            line for line in crumb.read_text(encoding="utf-8", errors="replace").splitlines()
            if line.strip()
        ]
    except OSError:
        lines = []
    said["uia_last_calls"] = lines[-20:]
    said["uia_calls_logged"] = len(lines)
    # Which process each of those lines came from, and which process is writing this
    # record. The breadcrumb is shared with the element helper, so "the walk died" and
    # "the shard died" are two different findings that look the same in a log: shard 4 at
    # 81c19a50 died with 0xc0000005 while its journal's last event was a passing teardown,
    # and the breadcrumb's lines all carried a pid that never appears in the journal. One
    # number here settles that on the next abort instead of an hour of reading.
    said["pid"] = os.getpid()
    pids: list[int] = []
    for line in lines:
        for part in line.split():
            if part.startswith("pid="):
                try:
                    seen_pid = int(part[4:])
                except ValueError:
                    continue
                if seen_pid not in pids:
                    pids.append(seen_pid)
                break
    said["uia_breadcrumb_pids"] = pids
    if sys.platform != "win32":
        return said
    queries = {
        "application": (
            "Get-WinEvent -LogName Application -MaxEvents 25 -ErrorAction SilentlyContinue | "
            "ForEach-Object { $_.TimeCreated.ToString('o') + ' ' + $_.ProviderName + ' ' + "
            "$_.Id + ' ' + ($_.Message -replace '\r?\n', ' ') }"
        ),
        "system": (
            "Get-WinEvent -LogName System -MaxEvents 25 -ErrorAction SilentlyContinue | "
            "ForEach-Object { $_.TimeCreated.ToString('o') + ' ' + $_.ProviderName + ' ' + "
            "$_.Id + ' ' + ($_.Message -replace '\r?\n', ' ') }"
        ),
    }
    for name, script in queries.items():
        try:
            done = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                capture_output=True, text=True, timeout=60,
            )
            said[name] = (done.stdout or "")[-8000:]
        except (OSError, subprocess.SubprocessError) as exc:
            said[name] = f"could not be read: {type(exc).__name__}: {exc}"
    try:
        (evidence / "death.json").write_text(json.dumps(said, indent=2), encoding="utf-8")
    except OSError:
        pass
    return said


def emit(text: str) -> None:
    """Write one piece of a child's output without ever raising on its characters.

    A test id can hold any character, and the Windows console is cp1252: printing
    `done 👍` to it raises UnicodeEncodeError, and that is what killed
    windows-shard (2) of run 52103849356 - not the failing test, the supervisor
    reporting it. The bytes go to the stream's own buffer as UTF-8, so the console's
    code page never sees them. A stream with no buffer (a capture object in a test)
    takes the text with its unencodable characters replaced, which also cannot raise.
    """
    sys.stdout.flush()
    buffer = getattr(sys.stdout, "buffer", None)
    if buffer is not None:
        buffer.write(text.encode("utf-8", errors="replace"))
        buffer.flush()
        return
    sys.stdout.write(text.encode("ascii", errors="replace").decode("ascii"))
    sys.stdout.flush()


def supervise(evidence: Path, *, shard: int | None, chunks: int, args: list[str], timeout_s: float = 1500) -> int:
    evidence = evidence.resolve()
    evidence.mkdir(parents=True, exist_ok=True)
    journal, fatal, com, summary, raw = (evidence / name for name in (
        "journal.jsonl", "primary-fatal.log", "comtypes.jsonl", "summary.json", "raw-pytest.log",
    ))
    for file in (journal, fatal, com, summary, raw):
        file.unlink(missing_ok=True)
    files = every_test_file()
    group = [] if shard is None else split(files, chunks)[shard - 1]
    if shard is not None and not group:
        raise ValueError("shard selects no test files")
    env = dict(os.environ)
    env["DRISHTI_SHARD_JOURNAL"], env["DRISHTI_SHARD_FATAL"], env["DRISHTI_COM_PROBE_FILE"] = map(str, (journal, fatal, com))
    # The breadcrumb: the last UI Automation call written before the call that faults. The
    # abort leaves no faulthandler record (it is an access violation, 0xC0000005), so the
    # only thing that survives is what was flushed before it.
    env["DRISHTI_UIA_BREADCRUMB"] = str(evidence / "uia-breadcrumb.log")
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONPATH"] = os.pathsep.join(filter(None, (str(ROOT), str(ROOT / "src"), env.get("PYTHONPATH"))))
    entry = [sys.executable, "-u", __file__, "_child", "-o", "addopts="]
    entry.extend(probe_wiring(evidence, env))
    if shard is None:
        entry.extend(["--collect-only", "-q"])
        entry.extend(args)
    else:
        entry.extend(["-vv", "-rs", "--thread-audit", *args, *group])
    # A surviving grandchild can keep stdout open after pytest aborts. A
    # regular file lets us follow progress without waiting for pipe EOF.
    deadline = time.monotonic() + timeout_s
    overran = False
    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    with raw.open("wb") as log, raw.open("rb") as current, subprocess.Popen(
        entry, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT, close_fds=True,
    ) as child:
        while child.poll() is None:
            if time.monotonic() >= deadline:
                overran = True
                child.kill()
                break
            if piece := current.read(64 * 1024):
                emit(decoder.decode(piece))
            else:
                time.sleep(0.05)
        actual = child.wait()
        end = raw.stat().st_size
        while current.tell() < end:
            piece = current.read(min(64 * 1024, end - current.tell()))
            if not piece:
                break
            emit(decoder.decode(piece))
        emit(decoder.decode(b"", final=True))
    events, issues = _read_events(journal)
    returns = [e for e in events if e["event"] == "pytest_returned"]
    declared = returns[0]["exit_code"] if len(returns) == 1 and events[-1] is returns[0] else None
    fatal_text = fatal.read_text(encoding="utf-8", errors="replace") if fatal.is_file() else ""
    incidents = incident_lines(fatal_text)
    outcome, aborts = classify(actual, declared, fatal_text, windows=sys.platform == "win32")
    if outcome == "completed_with_incident":
        # The session reached its end, so its verdict is pytest's verdict. The incident
        # stays in the summary and on stdout; it does not become the outcome.
        outcome = "pytest_failed" if actual != 0 else "passed"
        aborts = 0
    data, phase_issues = _events_summary(events, manifest=shard is None)
    issues.extend(phase_issues)
    if overran:
        issues.append(f"pytest exceeded {timeout_s:g}s; supervisor killed and reaped it")
    if [e["event"] for e in events].count("begin") != 1 or (events and events[0]["event"] != "begin"):
        issues.append("missing or repeated primary begin")
    if (overran and outcome != "primary_abort") or (outcome == "passed" and (issues or data["failures"])):
        outcome = "incomplete"
        aborts = None
    death = death_record(evidence, actual) if outcome == "primary_abort" else {}
    if death:
        # death_record already put these in the file; this only says them out loud.
        if death.get("uia_last_calls"):
            print("WINDOWS SHARD: the last UI Automation calls before the fault:")
            for line in death["uia_last_calls"]:
                print(f"  {line}")
    if death:
        print(f"WINDOWS SHARD: the process died with {death.get('windows_hex')}; the machine's "
              f"own record is in death.json and printed below.")
        for log_name in ("application", "system"):
            print(f"WINDOWS SHARD: {log_name} log, last 25 entries:")
            print(death.get(log_name, "")[-4000:])
    payload = {"schema": SCHEMA, "run": _run_key(), "python": sys.version.split()[0],
               "shard": shard, "chunks": chunks, "files": group, "outcome": outcome,
               "primary_aborts": aborts, "incidents": incidents, "death": death,
               "exit_code": actual, "windows_hex": f"0x{actual & 0xFFFFFFFF:08x}",
               "pytest_returned": declared, "issues": issues, **data}
    tmp = summary.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    tmp.replace(summary)
    print(f"WINDOWS SHARD {shard or 'manifest'}: {outcome}, aborts={aborts!r}, "
          f"collected={len(data['collected'])}, finished={data['finished_count']}, "
          f"failure records={len(data['failures'])}, not reached={len(data['not_reached'])}", flush=True)
    if another := data["last_activity"]:
        print(f"Last recorded: {another.get('nodeid')} {another.get('phase', 'start')}", flush=True)
    for incident in incidents:
        print(f"INCIDENT (survived, not an abort): {incident}", flush=True)
    if fatal_text:
        print("Primary pytest fatal stream:\n" + fatal_text, flush=True)
    return int(outcome != "passed")


def _read_summary(path: Path) -> dict[str, Any]:
    record = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(record, dict) or record.get("schema") != SCHEMA:
        raise ValueError("summary schema is missing or unsupported")
    return record


def _allowed_abort(path: Path, number: int) -> dict[str, Any] | None:
    """The allowance's own record, when it let this shard's abort through.

    A shard that aborted did not pass, and the aggregate must not take the shard's word for
    it that the death was the fault rather than a failure. The allowance is the only thing
    that can decide that, because it is the only thing that saw both attempts, so its
    record is what the aggregate reads - and it must name this shard, or it belongs to
    another one.
    """
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(record, dict) or record.get("shard") != number:
        return None
    return record


def _is_allowed_abort(shard: dict[str, Any]) -> bool:
    """The fault and nothing else: an abort, and not one failure record anywhere."""
    return (
        shard.get("outcome") == "primary_abort"
        and bool(shard.get("primary_aborts"))
        and not shard.get("failures")
    )


def aggregate(manifest_path: Path, shards_root: Path, chunks: int, proofs: list[str]) -> int:
    problems: list[str] = []
    try:
        manifest = _read_summary(manifest_path)
        planned = manifest["collected"]
        if (manifest["outcome"] != "passed" or manifest["shard"] is not None or manifest["chunks"] != chunks
                or manifest["run"] != _run_key() or not planned or len(set(planned)) != len(planned)):
            raise ValueError("manifest was not a complete result of this workflow attempt")
    except (OSError, KeyError, TypeError, ValueError) as exc:
        manifest, planned = {}, []
        problems.append(f"manifest: {exc}")
    seen: Counter[str] = Counter()
    passed: set[str] = set()
    for number in range(1, chunks + 1):
        try:
            shard = _read_summary(shards_root / f"shard-{number}" / "summary.json")
            if (shard["shard"] != number or shard["chunks"] != chunks or not manifest
                    or any(shard[key] != manifest[key] for key in ("run", "python"))):
                raise ValueError("shard identity does not match its manifest")
            print(f"Shard {number}/{chunks}: {shard['outcome']}, aborts={shard['primary_aborts']!r}, "
                  f"collected={len(shard['collected'])}, finished={shard['finished_count']}, "
                  f"failures={len(shard['failures'])}, skips/expected={len(shard['skips_and_expected'])}")
            for failure in shard["failures"]:
                print(f"  failed {failure.get('phase', 'collection')}: {failure['nodeid']}")
            allowed = _allowed_abort(shards_root / f"shard-{number}" / "abort-allowed.json", number)
            if shard["outcome"] != "passed" or shard["pytest_returned"] != 0 or shard["primary_aborts"] != 0:
                if allowed and _is_allowed_abort(shard):
                    # The allowance retried this shard, it aborted twice, and it recorded both
                    # attempts. The merge proceeds and the abort is visible here in the
                    # shard's own numbers - which is the rule, and a record that contradicted
                    # it would be worse than no record at all.
                    print(
                        f"Shard {number}/{chunks}: ABORT ALLOWED by the allowance, attempt 1 exit "
                        f"{allowed.get('attempt_1_exit', '?')}, attempt 2 exit "
                        f"{allowed.get('attempt_2_exit', '?')} "
                        f"({allowed.get('windows_hex', 'no hex recorded')}): "
                        f"{len(shard['collected'])} collected, {shard['finished_count']} finished, "
                        f"{len(shard.get('not_reached') or [])} not reached, "
                        f"{len(shard['failures'])} failure records. This is the crash, not a pass."
                    )
                else:
                    problems.append(f"shard {number} is not a completed pass")
            seen.update(shard["collected"])
            passed.update(shard["passed_native"])
        except (OSError, KeyError, TypeError, ValueError) as exc:
            print(f"Shard {number}/{chunks}: incomplete, aborts=unknown ({exc})")
            problems.append(f"shard {number} has no valid result")
    if seen != Counter(planned):
        problems.append(f"test membership mismatch: {len(Counter(planned) - seen)} missing, "
                        f"{len(seen - Counter(planned))} extra or duplicated IDs")
    for proof in proofs:
        witnesses = [node for node in planned if node.split("::", 1)[0].replace("\\", "/") == proof]
        if not witnesses or any(node not in passed for node in witnesses):
            problems.append(f"required native proof did not pass: {proof}")
    for problem in problems:
        print(f"GATE FAIL: {problem}")
    return int(bool(problems))


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "_child":
        return _child(argv[1:])
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="command", required=True)
    for command in ("manifest", "run"):
        parser = commands.add_parser(command)
        parser.add_argument("--evidence", type=Path, required=True)
        parser.add_argument("--chunks", type=int, default=4)
        parser.add_argument("--timeout-seconds", type=float, default=1500)
        if command == "run":
            parser.add_argument("--shard", type=int, required=True)
        parser.add_argument("pytest_args", nargs=argparse.REMAINDER)
    gate = commands.add_parser("aggregate")
    gate.add_argument("--manifest", type=Path, required=True)
    gate.add_argument("--shards", type=Path, required=True)
    gate.add_argument("--chunks", type=int, default=4)
    gate.add_argument("--proof", action="append", default=[])
    args = cli.parse_args(argv)
    if args.chunks < 1:
        cli.error("--chunks must be positive")
    if args.command == "aggregate":
        return aggregate(args.manifest, args.shards, args.chunks, args.proof or [DEFAULT_PROOF])
    shard = getattr(args, "shard", None)
    if shard is not None and not 1 <= shard <= args.chunks:
        cli.error("shard must be between 1 and --chunks")
    if args.pytest_args and args.pytest_args[0] != "--":
        cli.error("pytest options must follow --")
    if not 0 < args.timeout_seconds < float("inf"):
        cli.error("--timeout-seconds must be finite and positive")
    return supervise(args.evidence, shard=shard, chunks=args.chunks, args=args.pytest_args[1:],
                     timeout_s=args.timeout_seconds)


if __name__ == "__main__":
    raise SystemExit(main())
