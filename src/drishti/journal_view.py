"""The action journal, read back in order, with nothing acting on the machine.

`drishti replay` prints a recorded run: the loop's own log, written while a run is
happening, with a timing table. This reads the other file - the action journal, one
line per action, each line chained to the one before it - and answers the question a
person asks afterwards: what did it do to my machine, in order, and what is on each
line to show for it.

Replay here is a reader and nothing else. It opens the journal, checks the chain
line by line, and writes a page or a block of text. It sends no input, calls no
model and looks at no screen: it imports the journal's own digest and nothing that
can act. A line whose frame evidence is empty is shown as a line with no frame
evidence rather than filled in from the line above, and a line whose hash does not
match is named at its own number and still shown, because a replay that hid a
tampered line would be the thing it exists to catch.

The journal carries no run or session id - it is one file per install, and the
chain is what ties one run to the next - so a person chooses a window of time, not
a named run, and a gap between two lines is shown as the gap it is.
"""

from __future__ import annotations

import hashlib
import html
import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from drishti.engine.journal import GENESIS, digest
from drishti.engine.naming import tally as naming_tally

NO_FRAME_EVIDENCE = "no frame evidence on this line"
FOLLOWS = "follows the line before it"
FIRST = "the first line, from the genesis value"
EDITED = "its hash does not match its content, so the line was edited"
ORPHAN = "it does not follow the line above it, so a line was removed or moved"
UNREADABLE = "this is not a record the file can read"
UNCHECKED = "its own hash matches, but the chain above it is broken so it cannot be placed"

# The keys `screen_says` writes, in the order it writes them. `changed` can hold a
# bracketed rectangle with spaces in it, which is why the value pattern has a branch
# for brackets rather than a plain \S+.
_FIELD = re.compile(r"([a-z_]+)=(\[[^\]]*\]|\S+)")
_ELEMENT = re.compile(r"^(?:click|double|focus|type|point)\s+#(\d+)\b")
# The names `screen_says` writes, said in a sentence a person reads without a key.
_KEY_NAMES = {"seq": "sequence", "windows": "windows", "changed": "changed area"}
_VERBS_ON_A_CONTROL = ("click", "double", "focus", "type", "point")


@dataclass(frozen=True)
class Step:
    """One line of the journal, as it was written and as it reads now."""

    number: int
    at: float
    line: str
    before: str
    after: str
    sent: bool
    verified: bool
    detail: str
    digest: str
    prev: str
    verdict: str
    raw: str = ""
    # How the line aimed, when it aimed at the screen at all: `name` for a control
    # number, `pixel` for a coordinate, "" for a line that aimed at neither and for
    # every record written before the field existed. `engine.naming` counts these.
    by: str = ""

    @property
    def when(self) -> str:
        """The wall-clock time of the action, in the reader's own timezone."""
        return _clock(self.at)

    @property
    def day(self) -> str:
        return _day(self.at)

    @property
    def has_frame(self) -> bool:
        return bool(self.before.strip() or self.after.strip())

    @property
    def change(self) -> str:
        """What the two frames say changed, taken from the strings themselves."""
        return changed_between(self.before, self.after)


@dataclass(frozen=True)
class Replay:
    """A journal, read: its lines in order, the state of its chain, and the file."""

    path: Path
    steps: tuple[Step, ...]
    broken_at: int | None
    size: int
    digest: str
    read_at: float
    missing: bool = False

    @property
    def chain(self) -> str:
        if self.missing:
            return "no file"
        if not self.steps:
            return "nothing recorded"
        if self.broken_at is None:
            return f"intact across {len(self.steps)} lines"
        return f"broken at line {self.broken_at}"

    @property
    def span(self) -> str:
        """First and last action, in the reader's timezone."""
        if not self.steps:
            return "no actions"
        first = self.steps[0]
        last = self.steps[-1]
        if first.number == last.number:
            return f"{first.day} at {first.when}"
        if first.day == last.day:
            return f"{first.day}, {first.when} to {last.when}"
        return f"{first.day} {first.when} to {last.day} {last.when}"

    def within(self, since: float | None = None, until: float | None = None, last: int | None = None) -> Replay:
        """The same journal, narrowed to a window of time or to its most recent lines.

        Narrowing never changes a line: the steps are the ones the file holds, with
        their own numbers and verdicts. `broken_at` is kept even when the line it
        names is outside the window, so a narrowed view cannot look cleaner than the
        file it came from.
        """
        steps = [step for step in self.steps if (since is None or step.at >= since) and (until is None or step.at <= until)]
        if last is not None and last >= 0:
            steps = steps[-last:] if last else []
        return Replay(
            path=self.path,
            steps=tuple(steps),
            broken_at=self.broken_at,
            size=self.size,
            digest=self.digest,
            read_at=self.read_at,
            missing=self.missing,
        )


def _clock(at: float) -> str:
    try:
        return datetime.fromtimestamp(at).strftime("%H:%M:%S")
    except (OverflowError, OSError, ValueError):
        return "--:--:--"


def _day(at: float) -> str:
    try:
        return datetime.fromtimestamp(at).strftime("%d %b %Y")
    except (OverflowError, OSError, ValueError):
        return "unknown day"


def frame_fields(text: str) -> dict[str, str]:
    """The key=value pairs `screen_says` writes, in the order they appear."""
    return {key: value for key, value in _FIELD.findall(text)}


def changed_between(before: str, after: str) -> str:
    """What the screen said differently after the action than before it.

    Only what the two strings carry is compared: the client's sequence number, the
    window count and the area it said changed. A pair that says the same thing is
    reported as saying the same thing, because an action that changed nothing
    measurable is worth seeing, not worth smoothing over.
    """
    if not before.strip() and not after.strip():
        return NO_FRAME_EVIDENCE
    if not before.strip():
        return "the journal recorded a frame after this line and none before it"
    if not after.strip():
        return "the journal recorded a frame before this line and none after it"
    was, now = frame_fields(before), frame_fields(after)
    parts = []
    for key in list(was) + [key for key in now if key not in was]:
        if was.get(key) == now.get(key):
            continue
        name = _KEY_NAMES.get(key, key)
        parts.append(f"{name} {was.get(key, 'not recorded')} -> {now.get(key, 'not recorded')}")
    if not parts:
        return "the frame said the same thing before and after"
    return "; ".join(parts)


def control_note(line: str) -> str:
    """What a line says about the control it acted on, and what it does not say.

    A line that acts on an element carries the number the model was shown, and the
    journal does not keep the control's name beside it. Saying so is the honest
    reading: the number is evidence of which element of that turn, not of which
    button on the screen.
    """
    match = _ELEMENT.match(line.strip())
    if not match:
        return ""
    return f"element #{match.group(1)}: the journal keeps the number, not the control's name"


def read(path: Path, *, clock: Callable[[], float] = time.time) -> Replay:
    """Read a journal file. Nothing is written, locked or appended.

    Lines are numbered the way `Journal.verify()` numbers them - the nth record -
    which for a file the loop wrote is the nth line. The first record that does not
    follow is named; every record after it is still read and still checked against
    its own hash, and is marked as one that cannot be placed rather than as one that
    follows.
    """
    path = Path(path)
    read_at = clock()
    if not path.exists():
        return Replay(path=path, steps=(), broken_at=None, size=0, digest="", read_at=read_at, missing=True)
    raw = path.read_bytes()
    steps: list[Step] = []
    prev = GENESIS
    broken: int | None = None
    for text in raw.decode("utf-8", "replace").split("\n"):
        if not text.strip():
            continue
        step = _step(len(steps) + 1, text, prev, broken is None)
        if broken is None and step.verdict not in (FIRST, FOLLOWS):
            broken = step.number
        prev = step.digest or prev
        steps.append(step)
    return Replay(
        path=path,
        steps=tuple(steps),
        broken_at=broken,
        size=len(raw),
        digest=hashlib.sha256(raw).hexdigest(),
        read_at=read_at,
    )


def _step(number: int, raw: str, prev: str, linked: bool) -> Step:
    """One record: its fields, and whether it follows the one before it."""
    try:
        entry = json.loads(raw)
    except ValueError:
        entry = None
    if not isinstance(entry, dict):
        return Step(number, 0.0, "", "", "", False, False, "", "", "", UNREADABLE, raw)
    body = dict(entry)
    stored = body.pop("hash", None)
    recorded_prev = body.get("prev")
    if not isinstance(stored, str) or not isinstance(recorded_prev, str):
        return Step(number, _moment_of(body), _text_of(body, "line"), "", "", False, False, "", "", "", UNREADABLE, raw)
    intact = digest(body, recorded_prev) == stored
    if not linked:
        verdict = UNCHECKED if intact else EDITED
    elif recorded_prev != prev:
        verdict = ORPHAN
    elif not intact:
        verdict = EDITED
    else:
        verdict = FIRST if number == 1 else FOLLOWS
    return Step(
        number=number,
        at=_moment_of(body),
        line=_text_of(body, "line"),
        before=_text_of(body, "before"),
        after=_text_of(body, "after"),
        sent=body.get("sent") is True,
        verified=body.get("verified") is True,
        detail=_text_of(body, "detail"),
        digest=stored,
        prev=recorded_prev,
        verdict=verdict,
        raw=raw,
        by=str(body.get("by") or ""),
    )


def _records_of(replay: Replay) -> list[dict[str, object]]:
    """The replay's own records, parsed, for a counter that reads fields rather than text.

    A line whose record cannot be read is left out: it is already reported as a line the
    file cannot read, and a count that guessed at it would be the reader's opinion.
    """
    out: list[dict[str, object]] = []
    for step in replay.steps:
        try:
            entry = json.loads(step.raw)
        except ValueError:
            continue
        if isinstance(entry, dict):
            out.append(entry)
    return out


def _moment_of(body: dict[str, object]) -> float:
    value = body.get("at")
    return float(value) if isinstance(value, (int, float)) else 0.0


def _text_of(body: dict[str, object], key: str) -> str:
    value = body.get(key)
    return value if isinstance(value, str) else ""


def moment(text: str) -> float:
    """A local wall-clock time, as the journal stores its times: seconds since epoch."""
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        parsed = None
    if parsed is None or parsed.year == 1900:
        raise ValueError(f"{text!r} is not a time with a date; write it as 2026-12-18T07:12") from None
    return parsed.timestamp()


# --------------------------------------------------------------------- the text


def _flags(step: Step) -> str:
    out = f"{'sent' if step.sent else 'not sent'}, {'verified' if step.verified else 'not verified'}"
    if step.by:
        # The one thing a reader cannot get from the line text without parsing it.
        out += f", by {step.by}"
    return out


def render_text(replay: Replay) -> str:
    """The same reading as the page, for a terminal or a pasted log."""
    if replay.missing:
        return f"no journal at {replay.path}"
    if not replay.steps:
        return f"{replay.path}: no actions recorded"
    count = "1 action" if len(replay.steps) == 1 else f"{len(replay.steps)} actions"
    out = [
        f"{replay.path}",
        f"{count}, {replay.span}",
        f"chain {replay.chain}",
        # How the recorded lines aimed, counted from the records themselves rather than
        # from the line text: the product's claim is that it presses controls by name,
        # and this is the number that claim is worth.
        f"aim: {naming_tally(_records_of(replay)).sentence()}",
        f"file sha256 {replay.digest} ({replay.size} bytes)",
        "",
    ]
    previous: Step | None = None
    for step in replay.steps:
        if previous is None or step.day != previous.day:
            out.append(f"{step.day}")
        if previous is None:
            gap = ""
        else:
            waited = step.at - previous.at
            gap = f"  {_elapsed(waited)} after a break" if waited >= 300 else f"  {_elapsed(waited)} after the line before"
        if step.verdict == UNREADABLE:
            out.append(f"{step.number:>3}  {step.raw}  [not a record]{gap}")
            out.append(f"      chain   {step.verdict}")
            previous = step
            continue
        out.append(f"{step.number:>3}  {step.when}  {step.line}  [{_flags(step)}]{gap}")
        if step.verdict not in (FIRST, FOLLOWS):
            out.append(f"      chain   {step.verdict}")
        note = control_note(step.line)
        if note:
            out.append(f"      control {note}")
        if step.has_frame:
            out.append(f"      before  {step.before or 'not recorded'}")
            out.append(f"      after   {step.after or 'not recorded'}")
            out.append(f"      change  {step.change}")
        else:
            out.append(f"      frame   {NO_FRAME_EVIDENCE}")
        if step.detail:
            out.append(f"      detail  {step.detail}")
        if step.digest:
            out.append(f"      hash    {step.digest[:12]}")
        previous = step
    if replay.broken_at is not None:
        out.append("")
        out.append(f"the chain does not follow at line {replay.broken_at}; every line is shown as it is.")
    return "\n".join(out)


def _elapsed(seconds: float) -> str:
    if seconds < 0:
        return "out of order"
    if seconds < 1:
        return f"{seconds * 1000:.0f}ms"
    if seconds < 90:
        return f"{seconds:.1f}s"
    minutes, rest = divmod(int(round(seconds)), 60)
    if minutes < 90:
        return f"{minutes}m {rest}s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h {minutes}m"


# --------------------------------------------------------------------- the page


_STYLE = """
  :root {
    --paper: #fbfaf7; --ink: #151b2b; --muted: #565d6e; --faint: #868c99;
    --rule: #e3ded2; --rule-strong: #cdc6b6; --accent: #e9a13b; --bad: #a8412a;
    --sans: "Segoe UI", ui-sans-serif, -apple-system, "Helvetica Neue", Arial, sans-serif;
    --mono: "Cascadia Mono", ui-monospace, "SF Mono", Consolas, "Liberation Mono", monospace;
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --paper: #11151f; --ink: #f1ede2; --muted: #a9afbc; --faint: #7b8291;
      --rule: #242a38; --rule-strong: #333b4c; --bad: #e08a72;
    }
  }
  * { box-sizing: border-box; }
  html { -webkit-text-size-adjust: 100%; }
  body {
    margin: 0; background: var(--paper); color: var(--ink);
    font: 400 16px/1.55 var(--sans);
    font-variant-numeric: tabular-nums;
  }
  .wrap { max-width: 1040px; margin: 0 auto; padding: 0 24px 96px; }
  header { padding: 56px 0 22px; border-bottom: 3px solid var(--accent); }
  .eyebrow {
    font-size: 12px; letter-spacing: .09em; text-transform: uppercase;
    color: var(--muted); margin: 0 0 14px;
  }
  h1 { font-size: 32px; line-height: 1.14; letter-spacing: -.022em; margin: 0 0 10px; font-weight: 650; }
  .lede { margin: 0; max-width: 74ch; color: var(--muted); font-size: 15.5px; }
  dl.facts {
    display: grid; grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 0; margin: 26px 0 0; border-top: 1px solid var(--rule);
  }
  dl.facts div { padding: 12px 18px 12px 0; border-bottom: 1px solid var(--rule); }
  dl.facts dt {
    font-size: 11.5px; letter-spacing: .07em; text-transform: uppercase;
    color: var(--faint); margin-bottom: 3px;
  }
  dl.facts dd { margin: 0; font-size: 14.5px; word-break: break-word; }
  .hash { font-family: var(--mono); font-size: 12.5px; line-height: 1.45; }
  .bad { color: var(--bad); }
  .meta .no { color: var(--bad); }
  .ok { color: var(--ink); }
  .how {
    margin: 24px 0 0; padding: 14px 0 0; border-top: 1px solid var(--rule);
    font-size: 13.5px; color: var(--muted); max-width: 82ch;
  }
  .how b { font-weight: 600; color: var(--ink); }
  ol.steps { list-style: none; margin: 0; padding: 0; }
  li.day {
    margin: 34px 0 6px; font-size: 12px; letter-spacing: .07em; text-transform: uppercase;
    color: var(--faint); padding-bottom: 6px; border-bottom: 1px solid var(--rule-strong);
  }
  li.step { display: grid; grid-template-columns: 132px minmax(0, 1fr); gap: 20px; padding: 16px 0 15px; border-bottom: 1px solid var(--rule); }
  li.step.break { box-shadow: inset 3px 0 0 var(--bad); padding-left: 16px; }
  li.step.unchecked .chain.broken { color: var(--faint); }
  .gutter { color: var(--faint); font-family: var(--mono); font-size: 12.5px; line-height: 1.7; }
  .gutter .n { color: var(--muted); }
  .line { font-family: var(--mono); font-size: 14.5px; line-height: 1.5; margin: 0 0 5px; white-space: pre-wrap; word-break: break-word; }
  .meta { margin: 0; font-size: 12.5px; color: var(--muted); }
  .meta span + span::before { content: " · "; color: var(--faint); }
  .frames { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 4px 22px; margin: 11px 0 0; }
  .frames h2 {
    font-size: 11px; letter-spacing: .07em; text-transform: uppercase; color: var(--faint);
    margin: 0 0 3px; font-weight: 600;
  }
  .frames p { margin: 0; font-family: var(--mono); font-size: 12.5px; color: var(--ink); word-break: break-word; }
  .change { margin: 10px 0 0; font-size: 13.5px; color: var(--muted); }
  .change b { font-weight: 600; color: var(--ink); }
  .absent { margin: 10px 0 0; font-size: 13.5px; color: var(--bad); }
  .detail { margin: 8px 0 0; font-size: 13px; color: var(--muted); font-style: italic; }
  .chain { margin: 9px 0 0; font-family: var(--mono); font-size: 11.5px; color: var(--faint); word-break: break-all; }
  .chain.broken { color: var(--bad); font-family: var(--sans); font-size: 12.5px; }
  footer { margin-top: 44px; padding-top: 14px; border-top: 1px solid var(--rule); font-size: 12.5px; color: var(--faint); }
  @media (max-width: 720px) {
    dl.facts { grid-template-columns: 1fr; }
    li.step { grid-template-columns: 1fr; gap: 6px; }
    .frames { grid-template-columns: 1fr; }
  }
  @media print {
    body { background: #fff; color: #000; }
    .wrap { max-width: none; padding: 0; }
    li.step { break-inside: avoid; }
    .how, .change, .detail { color: #333; }
  }
"""


def render_html(replay: Replay) -> str:
    """One page that holds the whole journal and nothing else.

    No script, no stylesheet link, no image and no remote font: the page is the file
    plus the bytes written here, so opening it cannot fetch anything or do anything.
    Every line of the journal is on it once, in order, escaped - a line that holds
    markup is shown as text, because a journal holds what was typed.
    """
    title = f"Action journal · {len(replay.steps)} actions · chain {replay.chain}"
    parts = [
        "<!doctype html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        '<meta name="color-scheme" content="light dark">',
        f"<title>{html.escape(title)}</title>",
        f"<style>{_STYLE}</style>",
        "</head>",
        "<body>",
        '<div class="wrap">',
        "<header>",
        '<p class="eyebrow">Drishti · action journal</p>',
        f"<h1>{html.escape(_headline(replay))}</h1>",
        '<p class="lede">Every action the agent took, in the order it took them, with what '
        "the screen said before and after each one. Read from the journal file; nothing "
        "here sent an input, called a model or looked at the desktop.</p>",
        '<dl class="facts">',
        _fact("file", html.escape(str(replay.path))),
        _fact("actions", f"{len(replay.steps)}"),
        _fact("span", html.escape(replay.span)),
        _fact("chain", _chain_fact(replay)),
        _fact("size", f"{replay.size:,} bytes"),
        _fact("file sha256", f'<span class="hash">{html.escape(replay.digest or "not read")}</span>'),
        "</dl>",
        '<p class="how"><b>sent</b> means the client accepted the line, not that the screen '
        "changed. <b>verified</b> means something observed the effect. <b>change</b> is "
        "worked out from the two frame strings on the line; where a line carries no frame "
        "evidence, this page says so instead of filling it in.</p>",
        "</header>",
    ]
    if replay.missing:
        parts.append('<p class="absent">There is no journal at that path.</p>')
    elif not replay.steps:
        parts.append('<p class="absent">The journal is empty: no action has been recorded.</p>')
    else:
        parts.append('<ol class="steps">')
        previous: Step | None = None
        for step in replay.steps:
            if previous is None or step.day != previous.day:
                parts.append(f'<li class="day">{html.escape(step.day)}</li>')
            parts.append(_step_html(step, previous, replay.broken_at))
            previous = step
        parts.append("</ol>")
        if replay.broken_at is not None:
            parts.append(
                f'<footer>The chain does not follow at line {replay.broken_at}. Every line is '
                "shown as it is; a replay that hid one would be worth less than the file.</footer>"
            )
        else:
            parts.append(
                f'<footer>Read {html.escape(_clock(replay.read_at))} from the file above. The chain '
                f"was checked line by line and holds across all {len(replay.steps)}.</footer>"
            )
    parts += ["</div>", "</body>", "</html>", ""]
    return "\n".join(parts)


def _headline(replay: Replay) -> str:
    if replay.missing:
        return "No journal at that path"
    if not replay.steps:
        return "An empty journal"
    actions = "1 action" if len(replay.steps) == 1 else f"{len(replay.steps)} actions"
    return f"{actions}, {replay.span}"


def _fact(name: str, value: str) -> str:
    return f"<div><dt>{html.escape(name)}</dt><dd>{value}</dd></div>"


def _chain_fact(replay: Replay) -> str:
    if replay.broken_at is None:
        return f'<span class="ok">{html.escape(replay.chain)}</span>'
    return f'<span class="bad">{html.escape(replay.chain)}</span>'


def _step_html(step: Step, previous: Step | None, broken_at: int | None) -> str:
    if step.verdict in (FIRST, FOLLOWS):
        classes = "step"
    elif step.number == broken_at:
        classes = "step break"
    else:
        classes = "step unchecked"
    meta = [f'<span class="{"no" if not step.sent else ""}">{html.escape(_flags(step))}</span>']
    if previous is not None:
        gap = step.at - previous.at
        after = f"{_elapsed(gap)} after a break" if gap >= 300 else f"{_elapsed(gap)} after the line before"
        meta.append(f"<span>{html.escape(after)}</span>")
    rows = [
        f'<li class="{classes}" id="line-{step.number}">',
        f'<div class="gutter"><span class="n">{step.number}</span><br>{html.escape(step.when)}</div>',
        "<div>",
    ]
    if step.verdict == UNREADABLE:
        rows.append(f'<p class="line">{html.escape(step.raw)}</p>')
        rows.append(f'<p class="absent">{html.escape(UNREADABLE)}. The line is shown as it stands.</p>')
        rows.append("</div></li>")
        return "".join(rows)
    rows.append(f'<p class="line">{html.escape(step.line)}</p>')
    rows.append(f'<p class="meta">{"".join(meta)}</p>')
    note = control_note(step.line)
    if note:
        rows.append(f'<p class="change">{html.escape(note)}</p>')
    if step.has_frame:
        rows.append('<div class="frames">')
        rows.append(f'<div><h2>screen before</h2><p>{html.escape(step.before or "not recorded")}</p></div>')
        rows.append(f'<div><h2>screen after</h2><p>{html.escape(step.after or "not recorded")}</p></div>')
        rows.append("</div>")
        rows.append(f'<p class="change"><b>changed:</b> {html.escape(step.change)}</p>')
    else:
        rows.append(f'<p class="absent">{html.escape(NO_FRAME_EVIDENCE)}.</p>')
    if step.detail:
        rows.append(f'<p class="detail">{html.escape(step.detail)}</p>')
    if step.verdict in (FIRST, FOLLOWS):
        rows.append(f'<p class="chain">{html.escape(step.verdict)} · hash {html.escape(step.digest[:16])}</p>')
    else:
        rows.append(f'<p class="chain broken">{html.escape(step.verdict)} · hash {html.escape(step.digest[:16])}</p>')
    rows.append("</div></li>")
    return "".join(rows)


def as_dict(replay: Replay) -> dict[str, object]:
    """The same reading as an object, for a caller that wants the fields."""
    return {
        "path": str(replay.path),
        "missing": replay.missing,
        "actions": len(replay.steps),
        "chain": replay.chain,
        "broken_at": replay.broken_at,
        "sha256": replay.digest,
        "bytes": replay.size,
        "naming": naming_tally(_records_of(replay)).as_dict(),
        "lines": [
            {
                "number": step.number,
                "at": step.at,
                "line": step.line,
                "before": step.before,
                "after": step.after,
                "sent": step.sent,
                "verified": step.verified,
                "detail": step.detail,
                "hash": step.digest,
                "verdict": step.verdict,
                "by": step.by,
            }
            for step in replay.steps
        ],
    }


def write_html(replay: Replay, out: Path) -> Path:
    """Write the page. The only file this module ever writes."""
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render_html(replay), encoding="utf-8")
    return out
