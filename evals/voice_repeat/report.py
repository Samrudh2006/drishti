"""Render the same result.json as a standalone, escaped results page."""
from __future__ import annotations

from html import escape


def text(value):
    return escape(str(value)) if value is not None else "Not measured"


def yes(value):
    return "Yes" if value is True else "No" if value is False else "Unknown"


def learning(runs):
    if len(runs) != 2 or not all(run.get("client_ready") for run in runs):
        return "Not evaluated"
    before, after = runs
    new_skills = {name for name, digest in before["skills_after"].items()
                  if name not in before["skills_before"] and name in before["accepted_offers"]
                  and after["skills_before"].get(name) == digest}
    new_lessons = (set(before["lesson_after"]) - set(before["lesson_before"])) & set(after["lesson_before"])
    accepted = [call for call in after["planner_calls"] if call.get("completed_generation")]
    surfaced = new_skills.intersection(name for call in accepted for name in call["skills_presented"])
    if surfaced:
        return ("Run 2 delivered the skill saved in run 1 to a completed planner request: "
                + ", ".join(sorted(surfaced)) + ". This proves context reuse, not deterministic replay or a causal advantage.")
    if new_lessons.intersection(d for call in accepted for d in call["learned_line_hashes"]):
        return "Run 2 delivered the run-1 lesson to a completed planner request. This proves context reuse, not that it changed the outcome."
    if not accepted:
        return "Not observed: no completed second-run planner response corroborated the input."
    if not new_skills and not new_lessons:
        return "No new skill or lesson from run 1 was available to the second run."
    return "No run-1 learning was found in a completed run-2 planner request."



def click_cell(row):
    value = row["wrong_click_observed"]
    if value is None and row.get("client_ready") and row.get("submitted_ms") and row.get("planned_pointer_downs") == 0:
        return "Not exercised"
    return yes(value)


def render(r):
    m = r["machine"]
    runs = r["runs"]
    source = ("GitHub-hosted Windows runner" if m.get("ci") and m.get("runner_os") == "Windows" else
              "Windows machine outside GitHub Actions" if m["os"].startswith("Windows") else "Non-Windows check host")
    label = {"blocked": "Blocked before a complete result", "incomplete": "Did not complete both attempts",
             "task-failed": "The task did not pass", "inconclusive": "Inconclusive",
             "task-passed": "Both attempts passed the task check"}.get(r["status"], "Not yet scored")
    mode = "Human Telugu recording" if r["input"] == "voice" else "Typed Telugu control, speech not measured"
    planner = r.get("planner") or {}
    blocker = r.get("blocker")
    note = f'<p class="block"><strong>{text(blocker["stage"])}</strong>: {text(blocker["reason"])}</p>' if blocker else ""
    table = []
    for index, name in enumerate(("1 · Original layout", "2 · Moved controls")):
        if index >= len(runs):
            table.append(f"<tr><th>{name}</th><td colspan='5'>Not run</td></tr>")
            continue
        row = runs[index]
        span = row["elapsed_to_terminal_s"]
        table.append(f'<tr><th>{name}</th><td>{yes(row["completed"])}</td>'
                     f'<td>{text(row["target_activations"])}</td><td>{click_cell(row)}</td>'
                     f'<td>{text(row["steps_sent"])} / {text(row["steps_acknowledged_ok"])}</td>'
                     f'<td>{text(str(span) + " s" if span is not None else None)}</td></tr>')
    details = []
    for row in runs:
        names = [f'run-{row["layout"]}-before.png', f'run-{row["layout"]}-after.png']
        links = " · ".join(f'<a href="{name}">{caption}</a>' for name, caption in
                           zip(names, ("Before image", "After image"))) if row.get("evidence_complete") else "Screenshots incomplete."
        messages = [str(e.get("message", e.get("code", "unknown"))) for e in row.get("errors", [])]
        details.append(f'<p><strong>Run {text(row["layout"])}</strong>: app said {text(", ".join(row["terminal_states"]) or "no terminal state")}. '
                       f'Preview text: {text(row["preview_texts"])}. {links}</p>' +
                       (f'<p class="muted">{text("; ".join(messages))}</p>' if messages else ""))
    return f'''<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Drishti · Repeat and move</title>
<style>
:root{{color-scheme:light;--ink:#162b2b;--paper:#f2f5ed;--line:#c4d4ca;--strong:#1b5a4e}}
*{{box-sizing:border-box}} body{{background:var(--paper);color:var(--ink);margin:0;font:16px/1.55 system-ui,sans-serif}}
main{{max-width:920px;margin:auto;padding:clamp(24px,6vw,66px)}} header{{border-bottom:2px solid var(--ink);padding-bottom:20px}}
.kicker{{text-transform:uppercase;letter-spacing:.16em;font-weight:700;color:var(--strong);font-size:.76rem}}
h1{{font-size:clamp(2.35rem,7vw,4.1rem);line-height:1;letter-spacing:-.05em;margin:.3em 0}}
h2{{font-size:1.35rem;margin:1.45em 0 .4em}} h3{{font-size:1rem}} p{{margin:.45em 0 .8em}} .muted{{color:#455c51}}
.block{{padding:12px 16px;border-left:4px solid #a54b2a;background:#fff5ea}} .scroll{{overflow-x:auto}}
table{{width:100%;border-collapse:collapse;min-width:620px}} th,td{{text-align:left;padding:10px 9px;border-bottom:1px solid var(--line);vertical-align:top}}
thead th{{font-size:.85rem;background:#e0ebe3}} code{{font-family:ui-monospace,monospace;overflow-wrap:anywhere}} a{{color:#084c3a}}
dt{{font-weight:650;margin-top:.65rem}} dd{{margin:0}} footer{{margin-top:1.7em;border-top:1px solid var(--line);padding-top:1em}}
</style>
<main><header><p class="kicker">Drishti benchmark · {text(r["release"])}</p><h1>Repeat and move</h1>
<p><strong>{label}</strong> · {text(mode)}</p></header>
<h2>The task</h2><p lang="te">{text(r['task'])}</p><p>{text(r['translation'])}</p>
{note}
<h2>Two attempts</h2><div class="scroll" role="region" aria-label="Two attempts" tabindex="0"><table>
<thead><tr><th scope="col">Layout</th><th scope="col">Completed</th><th scope="col">Preview pressed</th><th scope="col">Wrong click observed</th><th scope="col">Steps sent / positive ACK</th><th scope="col">Elapsed</th></tr></thead>
<tbody>{''.join(table)}</tbody></table></div>
<p class="muted">Elapsed is task submission (or end of recording) to the terminal response, including failures. A positive ACK is what the client reported, not independent proof. Correct completion requires one Preview activation with exactly <code>hello</code>, read independently from the Windows app.</p>
{''.join(details)}
<h2>What moved, what carried over</h2><p>Move validated: <strong>{yes(r['move_verified']) if r.get('moves') else 'Not measured'}</strong>. The window and controls change position and tab order. The new Clear button covers the old Preview center.</p>
<p>{text(learning(runs))}</p>
<h2>Machine and inputs</h2><dl><dt>Date (UTC)</dt><dd>{text(r['timestamp_utc'])}</dd>
<dt>Machine</dt><dd>{text(source)} · {text(m['os'])} · {text(m['arch'])} · {text(m['logical_cpus'])} logical CPUs</dd>
<dt>Runner image</dt><dd>{text(m.get('image_os'))} · {text(m.get('image_version'))}</dd>
<dt>Installed version</dt><dd>{text(r.get('installed_brain_version'))}</dd><dt>Installer SHA-256</dt><dd><code>{text(r['installer_sha256'])}</code></dd>
<dt>Planner</dt><dd>{text(planner.get('tag'))} · Ollama {text(planner.get('ollama_version'))}<br><code>{text(planner.get('digest'))}</code></dd>
<dt>Speech model / WAV SHA-256</dt><dd>{text(r.get('speech_model'))} · <code>{text(r.get('audio_sha256'))}</code></dd></dl>
<h2>What this does not prove</h2><p>One task on one machine is not a ranking, a broad safety result, a test on a personal laptop, or a causal comparison of learning. The mouse instrumentation covers the fixture; it does not certify that no other window anywhere received input. A keyboard-only run does not exercise clicking. A missing or unmatched pointer receipt is unknown, including after a negative client ACK. No action or plan approval is sent. The voice lane feeds the fixed PCM to the normal local recognition protocol and does not test a physical microphone or room noise. The typed lane tests no speech at all.</p>
<footer><a href="report.json">Download the machine-readable report</a></footer>
</main></html>
'''
