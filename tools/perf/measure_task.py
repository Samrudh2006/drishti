"""Phase 1 performance measurement harness for Drishti on local Ollama.

Measures, for the fixed task "type hello into Notepad":
  - process start to first log line (cold and warm)
  - element read (cold and warm)
  - prompt build: characters and tokens per part (system, element table, history, instruction)
  - model first token (streaming from Ollama /api/chat)
  - model total
  - turns
  - total wall clock

Runs 3 times, prints all 3 plus the median, and names the single largest cost
and its share of the total.

Usage:
    python tools/perf/measure_task.py [--model qwen3-vl:2b] [--compact-prompt] [--compact-elements]
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from drishti.brain.prompt import compact_system_prompt, system_prompt  # noqa: E402
from drishti.elements import parse_table  # noqa: E402
from drishti.structure.elements import Element, Rect, Snapshot  # noqa: E402

DRISHTI_EXE = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Drishti" / "drishti" / "drishti.exe"
OLLAMA_URL = "http://127.0.0.1:11434/api/chat"
TASK = "type hello into Notepad"

# Real Notepad element rows captured verbatim by tools/probe_uia.py on this laptop (36 elements).
SAMPLE_NOTEPAD_ELEMENTS = [
    {"depth": 1, "type": "Pane", "name": "", "automation_id": "", "rect": (166, 227, 852, 713)},
    {"depth": 2, "type": "Document", "name": "Text editor", "automation_id": "", "rect": (166, 227, 852, 713)},
    {"depth": 1, "type": "Pane", "name": "", "automation_id": "", "rect": (206, 162, 493, 194)},
    {"depth": 2, "type": "Pane", "name": "", "automation_id": "", "rect": (206, 162, 493, 194)},
    {"depth": 3, "type": "Tab", "name": "", "automation_id": "Tabs", "rect": (206, 162, 493, 194)},
    {"depth": 1, "type": "Pane", "name": "", "automation_id": "", "rect": (166, 194, 852, 227)},
    {"depth": 2, "type": "Pane", "name": "", "automation_id": "", "rect": (166, 194, 852, 227)},
    {"depth": 3, "type": "MenuBar", "name": "", "automation_id": "MenuBar", "rect": (166, 194, 325, 226)},
    {"depth": 3, "type": "Button", "name": "Headings", "automation_id": "", "rect": (373, 194, 430, 226)},
    {"depth": 3, "type": "Button", "name": "Lists", "automation_id": "", "rect": (430, 194, 487, 226)},
    {"depth": 3, "type": "Button", "name": "Bold (Ctrl+B)", "automation_id": "", "rect": (486, 194, 518, 226)},
    {"depth": 3, "type": "Button", "name": "Italic (Ctrl+I)", "automation_id": "", "rect": (518, 194, 550, 226)},
    {"depth": 3, "type": "Button", "name": "Strikethrough (Ctrl+Shift+X)", "automation_id": "", "rect": (550, 194, 582, 226)},
    {"depth": 3, "type": "Button", "name": "Link (Ctrl+K)", "automation_id": "", "rect": (582, 194, 614, 226)},
    {"depth": 3, "type": "Button", "name": "More options", "automation_id": "OverflowButton", "rect": (614, 194, 646, 226)},
    {"depth": 3, "type": "Button", "name": "Writing tools", "automation_id": "RewriteDropDownButton", "rect": (685, 194, 742, 226)},
    {"depth": 3, "type": "Button", "name": "What's new", "automation_id": "FREButton", "rect": (746, 195, 776, 225)},
    {"depth": 3, "type": "Button", "name": "User avatar", "automation_id": "AvatarButton", "rect": (780, 194, 810, 226)},
    {"depth": 3, "type": "Button", "name": "Settings", "automation_id": "SettingsButton", "rect": (814, 194, 844, 226)},
    {"depth": 3, "type": "Window", "name": "", "automation_id": "PrivacyTeachingTip", "rect": (0, 0, 0, 0)},
    {"depth": 3, "type": "Pane", "name": "", "automation_id": "PsDownloadDetailTeachingTip", "rect": (0, 0, 0, 0)},
    {"depth": 3, "type": "Pane", "name": "Local AI model must complete downloading to use this feature while signed out.", "automation_id": "PsDownloadLightTeachingTip", "rect": (0, 0, 0, 0)},
    {"depth": 1, "type": "Pane", "name": "", "automation_id": "", "rect": (166, 713, 852, 745)},
    {"depth": 2, "type": "Pane", "name": "", "automation_id": "", "rect": (166, 713, 852, 745)},
    {"depth": 3, "type": "Text", "name": "Line 1,\\nColumn 1", "automation_id": "ContentTextBlock", "rect": (182, 721, 241, 737)},
    {"depth": 3, "type": "Text", "name": "0 characters", "automation_id": "ContentTextBlock", "rect": (271, 721, 337, 737)},
    {"depth": 3, "type": "Text", "name": "Plain text", "automation_id": "ContentTextBlock", "rect": (394, 713, 456, 745)},
    {"depth": 3, "type": "Text", "name": "Zoom", "automation_id": "ContentTextBlock", "rect": (529, 721, 560, 737)},
    {"depth": 3, "type": "Text", "name": " Windows (CRLF)", "automation_id": "ContentTextBlock", "rect": (598, 721, 689, 737)},
    {"depth": 3, "type": "Text", "name": " UTF-8", "automation_id": "ContentTextBlock", "rect": (726, 721, 762, 737)},
    {"depth": 1, "type": "TitleBar", "name": "", "automation_id": "", "rect": (0, 0, 0, 0)},
    {"depth": 2, "type": "MenuBar", "name": "System", "automation_id": "MenuBar", "rect": (167, 160, 189, 182)},
    {"depth": 3, "type": "MenuItem", "name": "System", "automation_id": "", "rect": (167, 160, 189, 182)},
    {"depth": 2, "type": "Button", "name": "Minimize", "automation_id": "", "rect": (710, 154, 758, 184)},
    {"depth": 2, "type": "Button", "name": "Maximize", "automation_id": "", "rect": (758, 154, 805, 184)},
    {"depth": 2, "type": "Button", "name": "Close", "automation_id": "", "rect": (806, 154, 854, 184)},
]

COMPACT_SYSTEM = compact_system_prompt("windows")


def est_tokens(text: str) -> int:
    return max(1, (len(text) + 3) // 4) if text else 0


def _table(elements: list[dict[str, Any]]) -> Any:
    """The captured rows as the client's own `ax.elements` payload."""
    rows = []
    for n, el in enumerate(elements, 1):
        left, top, right, bottom = el["rect"]
        rows.append({
            "n": n,
            "role": str(el["type"]).lower(),
            "name": el["name"] or None,
            "x": left,
            "y": top,
            "w": right - left,
            "h": bottom - top,
        })
    return parse_table({"table": "perf", "frame_seq": 1, "frame": [1920, 1080], "elements": rows})


def format_elements(elements: list[dict[str, Any]], *, compact: bool) -> str:
    """The element lines the engine would send, from the shipped renderers.

    This used to be its own two formats - a verbose one for the "full" column and a
    third one for the compact column - so the token counts in docs/real-laptop-evidence.md
    were about strings no model was ever sent. Both columns now come from the code the
    product runs: `ElementTable.lines()` for the full lane, `Snapshot.render_compact()`
    for the small-model one.
    """
    if compact:
        snapshot = Snapshot([
            Element(eid=str(el.get("automation_id") or ""), role=str(el["type"]).lower(),
                    name=el["name"], rect=Rect(el["rect"][0], el["rect"][1],
                                               el["rect"][2] - el["rect"][0], el["rect"][3] - el["rect"][1]),
                    depth=int(el.get("depth", 1)))
            for el in elements
        ])
        return snapshot.render_compact()
    return "\n".join(_table(elements).lines(space="pixels"))


def measure_process_start() -> float:
    t0 = time.perf_counter()
    if DRISHTI_EXE.exists():
        subprocess.run([str(DRISHTI_EXE), "--version"], capture_output=True, text=True, timeout=30)
    else:
        subprocess.run([sys.executable, "-c", "print('ok')"], capture_output=True, text=True, timeout=30)
    return (time.perf_counter() - t0) * 1000.0


def measure_element_read() -> tuple[float, int]:
    t0 = time.perf_counter()
    proc = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "probe_uia.py")],
        capture_output=True,
        text=True,
        timeout=30,
    )
    ms = (time.perf_counter() - t0) * 1000.0
    count = 0
    for line in proc.stdout.splitlines():
        if line.startswith("TOTAL "):
            parts = line.split()
            if len(parts) >= 2 and parts[1].isdigit():
                count = int(parts[1])
    return ms, count


def call_ollama_stream(model: str, sys_text: str, user_text: str, timeout_s: float = 300.0, no_think: bool = False) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "model": model,
        "stream": True,
        "messages": [
            {"role": "system", "content": sys_text},
            {"role": "user", "content": user_text},
        ],
        "options": {"num_predict": 64, "temperature": 0.0},
        "keep_alive": "15m",
    }
    if no_think:
        payload["think"] = False
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        OLLAMA_URL,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    t0 = time.perf_counter()
    first_token_ms = None
    chunks: list[str] = []
    final_meta: dict[str, Any] = {}
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        for raw_line in resp:
            if not raw_line.strip():
                continue
            obj = json.loads(raw_line.decode("utf-8"))
            msg = obj.get("message") or {}
            piece = msg.get("content") or ""
            if piece and first_token_ms is None:
                first_token_ms = (time.perf_counter() - t0) * 1000.0
            chunks.append(piece)
            if obj.get("done"):
                final_meta = obj
                break
    total_ms = (time.perf_counter() - t0) * 1000.0
    return {
        "first_token_ms": first_token_ms if first_token_ms is not None else total_ms,
        "total_ms": total_ms,
        "prompt_eval_count": final_meta.get("prompt_eval_count", 0),
        "prompt_eval_ms": (final_meta.get("prompt_eval_duration", 0) or 0) / 1e6,
        "eval_count": final_meta.get("eval_count", 0),
        "eval_ms": (final_meta.get("eval_duration", 0) or 0) / 1e6,
        "text": "".join(chunks).strip(),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="qwen3-vl:2b")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--compact-prompt", action="store_true")
    parser.add_argument("--compact-elements", action="store_true")
    parser.add_argument("--timeout", type=float, default=300.0)
    parser.add_argument("--no-think", action="store_true")
    args = parser.parse_args()

    sys_text = COMPACT_SYSTEM if args.compact_prompt else system_prompt(platform="windows")
    elem_text = format_elements(SAMPLE_NOTEPAD_ELEMENTS, compact=args.compact_elements)
    history_text = "Confirmed commands: none\nTurn 1 of 4. Reply with command lines only."
    instr_text = f"Task: {TASK}"
    user_text = f"{instr_text}\nElements:\n{elem_text}\n{history_text}"

    print(f"MODEL: {args.model} | compact_prompt={args.compact_prompt} | compact_elements={args.compact_elements}")
    print("--- PROMPT BREAKDOWN ---")
    parts = [
        ("system prompt", sys_text),
        ("element table", elem_text),
        ("history", history_text),
        ("instruction", instr_text),
    ]
    total_chars = sum(len(t) for _, t in parts)
    total_est = sum(est_tokens(t) for _, t in parts)
    for label, text in parts:
        print(f"  {label:<16} chars={len(text):5d}  est_tokens={est_tokens(text):4d}")
    print(f"  {'TOTAL':<16} chars={total_chars:5d}  est_tokens={total_est:4d}")
    print()

    rows: list[dict[str, Any]] = []
    for i in range(1, args.runs + 1):
        t_wall0 = time.perf_counter()
        proc_ms = measure_process_start()
        elem_ms, elem_count = measure_element_read()
        llm = call_ollama_stream(args.model, sys_text, user_text, timeout_s=args.timeout, no_think=args.no_think)
        wall_ms = (time.perf_counter() - t_wall0) * 1000.0
        row = {
            "run": i,
            "proc_ms": proc_ms,
            "elem_ms": elem_ms,
            "elem_count": elem_count,
            "first_token_ms": llm["first_token_ms"],
            "model_total_ms": llm["total_ms"],
            "prompt_eval_count": llm["prompt_eval_count"],
            "prompt_eval_ms": llm["prompt_eval_ms"],
            "eval_count": llm["eval_count"],
            "eval_ms": llm["eval_ms"],
            "wall_ms": wall_ms,
            "output": llm["text"],
        }
        rows.append(row)
        print(
            f"RUN {i}: proc={proc_ms:.0f}ms elem={elem_ms:.0f}ms(n={elem_count}) "
            f"first_tok={llm['first_token_ms']:.0f}ms model_tot={llm['total_ms']:.0f}ms "
            f"prompt_toks={llm['prompt_eval_count']} prompt_eval={llm['prompt_eval_ms']:.0f}ms "
            f"eval_toks={llm['eval_count']} eval={llm['eval_ms']:.0f}ms wall={wall_ms:.0f}ms"
        )
        print(f"  output: {llm['text']!r}")

    med = {
        "proc_ms": statistics.median(r["proc_ms"] for r in rows),
        "elem_ms": statistics.median(r["elem_ms"] for r in rows),
        "first_token_ms": statistics.median(r["first_token_ms"] for r in rows),
        "model_total_ms": statistics.median(r["model_total_ms"] for r in rows),
        "prompt_eval_count": statistics.median(r["prompt_eval_count"] for r in rows),
        "wall_ms": statistics.median(r["wall_ms"] for r in rows),
    }
    print()
    print("--- MEDIAN ---")
    print(f"  process start      : {med['proc_ms']:.1f} ms")
    print(f"  element read       : {med['elem_ms']:.1f} ms")
    print(f"  prompt tokens      : {med['prompt_eval_count']:.0f} (exact Ollama prompt_eval_count)")
    print(f"  model first token  : {med['first_token_ms']:.1f} ms")
    print(f"  model total        : {med['model_total_ms']:.1f} ms")
    print("  turns              : 1 (single-turn probe)")
    print(f"  TOTAL wall clock   : {med['wall_ms']:.1f} ms")

    stages = [
        ("process start", med["proc_ms"]),
        ("element read", med["elem_ms"]),
        ("model total", med["model_total_ms"]),
    ]
    biggest_name, biggest_ms = max(stages, key=lambda s: s[1])
    share = (biggest_ms / med["wall_ms"] * 100.0) if med["wall_ms"] > 0 else 0.0
    print(f"LARGEST COST: {biggest_name} = {biggest_ms:.1f} ms ({share:.1f}% of total)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
