"""The practice page: three lessons in one screen, and nothing that needs a key.

Same rules as the first-run page it sits beside: no framework, no build step, no
external asset, because the machine it loads on may have no internet at all. Every
reading on it comes back from the server in `practice.py`; the page carries out the line
the server planned and reports what the canvas says afterwards, so the screen cannot claim
a press the canvas did not see.

One thing here is deliberately not like the real product, and the page says so where a
person can read it: the press is the browser's own activation of the control at the point
the resolver chose. The pointer is never moved, so nothing outside this page is touched
and no permission is asked for. That is the trade this whole mode is built on - learn it
here, where being wrong costs nothing.
"""

from __future__ import annotations

from ..engine import model_defaults

PAGE = """<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="theme-color" content="#0e1116">
<title>Drishti: practice</title>
<style>
  :root { color-scheme: dark; --ink:#0e1116; --card:#171c24; --line:#242c38; --text:#e8edf4;
          --dim:#8b97a8; --accent:#5ee0c8; --warn:#ffb454; --bad:#ff6b6b; --code:#0f141b; }
  * { box-sizing: border-box; -webkit-tap-highlight-color: transparent; }
  html, body { margin:0; background:var(--ink); color:var(--text);
    font: 16px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
  body { padding: 34px 18px 56px; max-width: 560px; margin: 0 auto; }
  header { display:flex; align-items:center; gap:12px; margin-bottom: 22px; }
  .eye { width:30px; height:30px; border-radius:50%; border:2px solid var(--accent); position:relative; flex:0 0 auto; }
  .eye::after { content:""; position:absolute; inset:8px; border-radius:50%; background:var(--accent); }
  h1 { font-size:19px; font-weight:600; margin:0; letter-spacing:.2px; }
  #chip { margin-left:auto; font-size:13px; color:var(--dim); border:1px solid var(--line);
    border-radius:999px; padding:4px 12px; }
  #chip.on { color:var(--accent); border-color:#2a4a45; }
  .card { background:var(--card); border:1px solid var(--line); border-radius:16px; padding:20px 20px 18px; margin-bottom:13px; }
  .card h2 { font-size:15px; font-weight:600; margin:0 0 6px; letter-spacing:.2px; display:flex; gap:9px; align-items:center; }
  .card h2 .n { width:21px; height:21px; border-radius:50%; background:#202834; color:var(--dim);
    font:600 12px/21px ui-monospace, Menlo, monospace; text-align:center; flex:0 0 auto; }
  .card.now h2 .n { background:var(--accent); color:#06221d; }
  .card.past h2 .n { background:#2a4a45; color:var(--accent); }
  .sub { color:var(--dim); font-size:14px; margin:0 0 14px; }
  .lead { font-size:23px; line-height:1.3; font-weight:600; letter-spacing:-.2px; margin:0 0 8px; }
  .keys { display:flex; gap:8px; align-items:center; margin:4px 0 14px; flex-wrap:wrap; }
  kbd { font: 600 15px/1 ui-monospace, SFMono-Regular, Menlo, monospace; background:#0f141b; color:var(--text);
    border:1px solid #2c3543; border-bottom-width:3px; border-radius:9px; padding:11px 14px; }
  .keys .plus { color:var(--dim); font-size:13px; }
  .status { display:flex; gap:10px; align-items:flex-start; padding:11px 13px; border-radius:12px;
    background:var(--code); border:1px solid var(--line); font-size:14px; }
  .dot { width:9px; height:9px; border-radius:50%; background:var(--warn); margin-top:6px; flex:0 0 auto; }
  .dot.ok { background:var(--accent); }
  code, .mono { font: 13px/1.45 ui-monospace, SFMono-Regular, Menlo, monospace; }
  code { background:var(--code); color:#d9e6f2; border:1px solid var(--line); border-radius:9px;
    padding:9px 11px; display:block; overflow-x:auto; white-space:nowrap; }
  .row { display:flex; gap:8px; align-items:stretch; margin:0 0 10px; }
  .row:last-child { margin-bottom:0; }
  button { font:inherit; font-weight:600; border:0; border-radius:11px; padding:12px 16px; background:var(--accent);
    color:#06221d; cursor:pointer; }
  button:disabled { opacity:.4; cursor:default; }
  button.ghost { background:transparent; color:var(--text); border:1px solid var(--line); }
  button.small { padding:9px 13px; font-size:13.5px; }
  input[type=text] { width:100%; background:var(--code); color:var(--text); border:1px solid var(--line);
    border-radius:11px; padding:13px; font:inherit; }
  input[type=text]:focus, button:focus-visible { outline:2px solid #2f6f66; outline-offset:1px; }
  .chips { display:flex; flex-wrap:wrap; gap:7px; margin:10px 0 0; }
  .chips button { font: 12.5px/1 ui-monospace, Menlo, monospace; background:#131a23; color:var(--dim);
    border:1px solid var(--line); border-radius:999px; padding:8px 11px; font-weight:500; }
  .chips button:hover { color:var(--text); border-color:#2f6f66; }
  .chips button.now { color:var(--accent); border-color:#2f6f66; background:#13211f; }
  #canvas { position:relative; background:var(--code); border:1px solid var(--line); border-radius:14px;
    padding:14px 14px 12px; margin:0 0 12px; }
  #canvas .bar { display:flex; gap:8px; align-items:center; color:var(--dim); font:12px/1 ui-monospace, Menlo, monospace;
    margin:0 0 12px; letter-spacing:.3px; }
  #canvas .bar .lit { width:8px; height:8px; border-radius:50%; background:#2c3543; }
  #canvas .bar .lit.on { background:var(--accent); }
  .ctl { display:flex; align-items:center; gap:10px; padding:9px 10px; border-radius:10px; margin:0 0 6px; }
  .ctl:last-child { margin-bottom:0; }
  .ctl .name { font-size:14px; color:var(--text); flex:0 0 auto; min-width:118px; }
  .ctl input[type=text] { padding:8px 10px; font-size:14px; border-radius:8px; }
  .ctl input[type=checkbox] { width:19px; height:19px; accent-color:var(--accent); }
  .ctl button { padding:8px 13px; font-size:13.5px; }
  .ctl.target { background:#131f22; box-shadow: 0 0 0 1px #2f6f66 inset; }
  .ctl.pressed { animation: flash .9s ease-out; }
  @keyframes flash { 0% { background:#1d3a37; } 100% { background:transparent; } }
  #log { color:var(--dim); font: 12.5px/1.6 ui-monospace, Menlo, monospace; white-space:pre-wrap; min-height:20px; }
  #log b { color:var(--accent); font-weight:600; }
  #log i { color:var(--warn); font-style:normal; }
  .muted { color:var(--dim); font-size:13px; }
  .hidden { display:none !important; }
  footer { margin-top:20px; color:var(--dim); font-size:12.5px; }
  a { color:var(--accent); text-decoration:none; border-bottom:1px solid #2a4a45; }
  #proof { margin:2px 0 14px; }
  .proof-line { font: 12.5px/1.7 ui-monospace, Menlo, monospace; color:var(--dim); }
  .proof-line b { color:var(--text); font-weight:600; }
  .next { margin:0; padding:0; list-style:none; counter-reset:n; }
  .next li { position:relative; padding:0 0 12px 30px; font-size:14.5px; counter-increment:n; }
  .next li::before { content:counter(n); position:absolute; left:0; top:1px; width:21px; height:21px;
    border-radius:50%; background:#202834; color:var(--dim); font:600 12px/21px ui-monospace, Menlo, monospace;
    text-align:center; }
  .next .note { display:block; color:var(--dim); font-size:13px; margin-top:3px; }
</style>

<header>
  <div class="eye"></div>
  <h1>Drishti</h1>
  <div id="chip">practice</div>
</header>

<div class="card">
  <p class="lead">Three keys, one sentence, and it presses what you named.</p>
  <p class="sub">This runs inside Drishti's own window. No model key, no network, and
     nothing on your desktop is touched.</p>
  <div class="status"><div class="dot" id="s1dot"></div><div id="s1text">Starting&hellip;</div></div>
</div>

<div class="card now" id="c1">
  <h2><span class="n">1</span> Hold the three keys</h2>
  <div class="keys"><kbd>Ctrl</kbd><span class="plus">+</span><kbd>Alt</kbd><span class="plus">+</span><kbd>Space</kbd></div>
  <p class="sub" style="margin-bottom:0">Press all three and hold them for a moment.
    <span class="muted">Here they only count while this window is in front. On the real thing they work anywhere.</span></p>
  <div id="holdsay" class="muted" style="margin-top:8px"></div>
</div>

<div class="card" id="c2">
  <h2><span class="n">2</span> Say what you want</h2>
  <p class="sub">Type it and press Enter. This canvas knows three sentences; a model reads
     anything you say, and that is the one thing here that is not the real thing.</p>
  <div class="row"><input type="text" id="ask" autocomplete="off" autocapitalize="off" spellcheck="false"
     placeholder="tick practice done"></div>
  <div class="chips" id="chips"></div>
  <div id="saysay" class="muted" style="margin-top:10px"></div>
</div>

<div class="card" id="c3">
  <h2><span class="n">3</span> Watch it press the control you named</h2>
  <div id="canvas">
    <div class="bar"><span class="lit" id="lit"></span><span>practice canvas &middot; our window</span></div>
    <div class="ctl" id="ctl-practice-note">
      <span class="name">Practice note</span>
      <input type="text" id="practice-note" data-control="practice-note" data-role="edit"
             data-title="Practice note" value="" autocomplete="off">
    </div>
    <div class="ctl" id="ctl-practice-done">
      <span class="name">Practice done</span>
      <input type="checkbox" id="practice-done" data-control="practice-done" data-role="checkbox"
             data-title="Practice done">
    </div>
    <div class="ctl" id="ctl-practice-finish">
      <span class="name">Finish practice</span>
      <button id="practice-finish" data-control="practice-finish" data-role="button"
              data-title="Finish practice" class="ghost small">Finish</button>
    </div>
  </div>
  <div id="log"></div>
</div>

<div class="card hidden" id="done">
  <h2>That was the whole thing</h2>
  <p class="sub" id="measured"></p>
  <div id="proof"></div>
  <ol class="next">
    <li><b>Hold the three keys anywhere</b> and say what you want. The window in front of you is the one it works on.
      <span class="note">Ctrl+Alt+Space is global once Drishti is running, not just in this window.</span></li>
    <li><b>Give it something to think with.</b> A free key from
      <a href="https://openrouter.ai/keys" target="_blank" rel="noreferrer">openrouter.ai/keys</a>, then in a terminal:
      <code id="setx">setx OPENROUTER_API_KEY "sk-or-..."</code>
      <span class="note">Close Drishti and open it again, and the setup page turns green. Drishti asks only for <span class="mono">:free</span> models.</span></li>
    <li><b>Or keep everything on this machine.</b> Install
      <a href="https://ollama.com/download" target="_blank" rel="noreferrer">Ollama</a>, run
      <code id="pull">ollama pull qwen3-vl:8b</code>
      <span class="note">Then press <b>Use this model</b> on the setup page.</span></li>
  </ol>
  <div class="row" style="margin-top:6px">
    <a href="./" id="back" style="align-self:center">Back to the setup page</a>
  </div>
  <p class="muted" style="margin-top:12px">Nothing you just did needed a key, a network or a permission. The key is only for the real thing.</p>
</div>

<footer>This page is served on this PC only, at 127.0.0.1.</footer>

<script>
const BASE = location.pathname.replace(/\\/practice$/, "");
const $ = (id) => document.getElementById(id);
let state = null;
let busy = false;

function text(id, value) { const el = $(id); if (el) el.textContent = value; }

function controls() {
  // The table the resolver reads: each control's own box, measured now, in the same
  // pixels document.elementFromPoint uses. A box that has not been laid out yet is
  // left out rather than sent as zeros.
  const out = [];
  document.querySelectorAll("input[data-control], button[data-control]").forEach((el) => {
    const r = el.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0) return;
    out.push({
      id: el.dataset.control,
      role: el.dataset.role || "button",
      title: el.dataset.title || "",
      x: Math.round(r.left), y: Math.round(r.top),
      w: Math.round(r.width), h: Math.round(r.height),
      value: el.value || "", checked: !!el.checked, finished: el.dataset.finished === "1",
      disabled: !!el.disabled
    });
  });
  return out;
}

function canvasRect() {
  const r = $("canvas").getBoundingClientRect();
  return {x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height)};
}

function render(s) {
  state = s;
  const phase = s.phase;
  $("chip").className = phase === "done" ? "on" : "";
  text("chip", phase === "done" ? "done" : "practice");
  $("c1").className = "card " + (s.chord ? "past" : "now");
  $("c2").className = "card " + (s.chord ? (s.current ? "now" : "past") : "");
  $("c3").className = "card " + (s.current && s.chord ? "now" : "");
  $("s1dot").className = "dot " + (s.chord ? "ok" : "");
  text("s1text", s.chord
    ? "Keys held. Now say what you want, and it presses the control you named."
    : "Hold the three keys below to start. Nothing here needs a key, a network or a permission.");
  $("ask").disabled = !s.chord || !s.current;
  const list = $("chips");
  if (list.dataset.built !== String(s.sentences.length)) {
    list.innerHTML = "";
    s.sentences.forEach((sentence) => {
      const b = document.createElement("button");
      b.type = "button"; b.textContent = sentence;
      b.onclick = () => { $("ask").value = sentence; $("ask").focus(); };
      list.appendChild(b);
    });
    list.dataset.built = String(s.sentences.length);
  }
  document.querySelectorAll(".ctl").forEach((row) => row.classList.remove("target"));
  if (s.current) {
    const row = $("ctl-" + s.current);
    if (row) row.classList.add("target");
  }
  document.querySelectorAll("#chips button").forEach((b) => {
    b.className = (s.current_sentence && b.textContent === s.current_sentence) ? "now" : "";
  });
  if (s.current_sentence && s.chord && !s.done) text("saysay", "Next: " + s.current_sentence);
  if (s.done) showDone(s.record);
}

// The log keeps the last few lines rather than only the newest one: "read press #2" and
// "pressed press #2" are two different facts, and the first is the one that shows the name
// was resolved before anything was pressed.
const lines = [];
function log(html, keep) {
  if (!keep) lines.length = 0;
  lines.push(html);
  while (lines.length > 4) lines.shift();
  $("log").innerHTML = lines.join("<br>");
}

function showDone(record) {
  $("done").classList.remove("hidden");
  if (!record) { text("measured", "Finished."); return; }
  const proof = $("proof");
  if (proof && !proof.dataset.built && record.tasks) {
    proof.innerHTML = "";
    record.tasks.forEach((task) => {
      const line = document.createElement("div");
      line.className = "proof-line";
      line.innerHTML = "<b>" + task.line + "</b> &rarr; " + task.name +
        " <span style='color:var(--accent)'>&check;</span>";
      proof.appendChild(line);
    });
    proof.dataset.built = "1";
  }
  const whole = record.seconds_install_to_first_task;
  const inside = record.seconds_in_practice;
  const parts = [];
  if (whole !== null && whole !== undefined) parts.push("from install to your first finished task: <b>" + whole + " s</b>");
  parts.push("in this practice: " + inside + " s");
  $("measured").innerHTML = parts.join(" &middot; ") + ". Written to practice.json, so the number is not just this screen.";
  $("chip").className = "on";
  text("chip", "done");
}

async function post(path, body) {
  const r = await fetch(BASE + path, {
    method: "POST", cache: "no-store",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify(body || {})
  });
  const data = await r.json().catch(() => ({}));
  if (data.state) render(data.state);
  return data;
}

// -- lesson 1: the chord, read in our own window ---------------------------
const down = new Set();
let heldFrom = 0;

function chordDown() { return down.has("Control") && down.has("Alt") && down.has("Space"); }

function report(heldMs, released) {
  post("/api/practice/hold", {keys: Array.from(down), held_ms: heldMs}).then((data) => {
    if (!data.state) return;
    if (data.state.chord) {
      text("holdsay", "Held for " + (heldMs / 1000).toFixed(1) + " s. That is the gesture.");
    } else if (released) {
      text("holdsay", "That was " + Math.round(heldMs) + " ms. Hold them together a moment longer.");
    }
  });
}

window.addEventListener("keydown", (event) => {
  if (event.key === "Control" || event.key === "Alt" || event.key === " ") {
    // Space is the chord's third key, and it is also how a checkbox is ticked, how
    // a button is pressed and how a space gets into a sentence. Cancelling it
    // everywhere keeps the page from scrolling while the chord is held, and it also
    // kills the keyboard for every control on the page: the practice's own checkbox
    // could not be ticked and the box a person types into could not take a space.
    // So the scroll is suppressed everywhere except on a control that takes Space
    // for itself.
    const takesSpace = event.target && event.target.closest
      && event.target.closest("input, textarea, select, button, [contenteditable='true']");
    if (event.key === " " && !takesSpace) event.preventDefault();
    if (event.key === "Control" || event.key === "Alt") event.preventDefault();
    if (!chordDown()) down.add(event.key === " " ? "Space" : event.key);
    if (chordDown() && !heldFrom) { heldFrom = performance.now(); $("lit").className = "lit on"; }
  }
});

window.addEventListener("keyup", (event) => {
  if (!(event.key === "Control" || event.key === "Alt" || event.key === " ")) return;
  const was = heldFrom;
  if (was) { heldFrom = 0; $("lit").className = "lit"; report(performance.now() - was, true); }
  down.delete(event.key === " " ? "Space" : event.key);
});

// -- lesson 2: the sentence ------------------------------------------------
async function say(textValue) {
  if (busy) return;
  const asked = (textValue || "").trim();
  if (!asked) { text("saysay", "Say what it should do first."); return; }
  busy = true;
  $("ask").disabled = true;
  // The canvas comes into view before it is measured, so the point the resolver picks is
  // on the screen it will be pressed on. Without this a phone user types at the top of a
  // long page and the press lands on a control that is below the fold, where
  // elementFromPoint has nothing to hit and the press would be reported as a miss for a
  // reason that has nothing to do with the name.
  if (state && state.current) {
    // `current` is the lesson's key ("tick"), not the control's id ("practice-done"):
    // the row is named after the control, so the key has to be looked up in the table
    // first. With the key alone the row was never found, nothing scrolled, and on a
    // window shorter than the page the press landed on a point below the fold where
    // elementFromPoint has nothing to hit - a miss recorded against a correct sentence.
    const task = (state.tasks || []).find((item) => item.key === state.current);
    const target = $("ctl-" + ((task && task.control) || state.current));
    if (target) target.scrollIntoView({block: "center"});
  }
  await new Promise((resolve) => setTimeout(resolve, 60));
  await post("/api/practice/canvas", {controls: controls(), canvas: canvasRect()});
  const data = await post("/api/practice/say", {text: asked, controls: controls(), canvas: canvasRect()});
  busy = false;
  $("ask").disabled = false;
  if (!data.ok) {
    const near = (data.near || []).length ? " Nearest: " + data.near.join(", ") : "";
    text("saysay", data.error + near);
    log("<i>" + asked + "</i> &rarr; nothing pressed", true);
    return;
  }
  text("saysay", "Read as " + data.line + ".");
  log("read <b>" + data.line + "</b> &rarr; found " + data.name + " as #" + data.n + " (" + data.role +
      ") at (" + data.centre[0] + "," + data.centre[1] + ")");
  // The beat: the person is meant to watch the press happen, not find it already done.
  await new Promise((resolve) => setTimeout(resolve, 550));
  await carry(data);
  $("ask").value = "";
}

// True only while this page is activating a control itself, so its own handlers can
// tell Drishti's press from a person's.
let ours = false;

async function carry(plan) {
  // The point is measured again here, at the moment of the press, not taken from the
  // table the resolver read. Between that reading and this press the page writes the
  // line it read into `#saysay`, which reflows everything under it and moves the canvas
  // by a line's height - so the point that was over the control a moment ago is over
  // the row above it now, and a correct sentence is recorded as a miss. A real client
  // asks for a fresh frame before it acts for the same reason.
  const target = document.getElementById(plan.control);
  let x = plan.centre[0], y = plan.centre[1];
  if (target) {
    const box = target.getBoundingClientRect();
    if (box.width > 0 && box.height > 0) {
      x = Math.round(box.left + box.width / 2);
      y = Math.round(box.top + box.height / 2);
    }
  }
  const under = document.elementFromPoint(x, y);
  const control = under && under.closest ? under.closest("[data-control]") : null;
  const hit = control ? control.dataset.control : (under ? under.id || under.tagName.toLowerCase() : null);
  const row = control ? $("ctl-" + control.dataset.control) : null;
  if (row) { row.classList.remove("target"); row.classList.add("pressed"); }
  if (target) {
    if (plan.kind === "type") {
      target.focus();
      let inserted = false;
      try { inserted = document.execCommand("insertText", false, plan.text); } catch (e) { inserted = false; }
      if (!inserted) { target.value = plan.text; target.dispatchEvent(new Event("input", {bubbles: true})); }
    } else {
      // The browser's own activation of the control at that point. The pointer is not
      // moved: practice must not take the desktop, and a real click on the person's
      // browser window is exactly the thing this mode exists to avoid.
      //
      // `ours` says who is pressing. The finish button's own handler answers a person's
      // click with "say the sentence and let Drishti do it"; without this flag that
      // sentence was written into the log for Drishti's own press as well, so the page
      // told the person they had clicked a button they never touched.
      ours = true;
      try { target.click(); } finally { ours = false; }
      if (plan.control === "practice-finish") target.dataset.finished = "1";
    }
  }
  const data = await post("/api/practice/carried", {hit: hit, controls: controls(), canvas: canvasRect()});
  if (data.ok) {
    log("pressed <b>" + plan.line + "</b> &rarr; " + plan.name + " changed. Verified on the canvas.", true);
  } else {
    log("<i>" + (data.error || "the press did not reach the control") + "</i>", true);
  }
}

$("ask").addEventListener("keydown", (event) => {
  if (event.key === "Enter") { event.preventDefault(); say($("ask").value); }
});

// The finish button on the canvas is the control the last sentence presses. A person
// pressing it with the mouse is told what it is for rather than counted: the lesson is
// that Drishti presses it, and a task marked done by a human's own click is the one
// thing this page must never record.
$("practice-finish").addEventListener("click", () => {
  if (ours) return;  // Drishti's own press: the lesson, not a person's click
  log("That is the button the last sentence presses. Say <b>press finish practice</b> and let Drishti do it.");
});

$("back").href = BASE + "/";

fetch(BASE + "/api/practice", {cache: "no-store"})
  .then((r) => r.json())
  .then((s) => { if (s && s.phase) render(s); })
  .catch(() => {});
</script>
</html>
"""


# The last card tells a person how to keep everything on this machine. The command it
# prints is the model this build actually offers, taken from the one place that names it:
# the page used to name the 8B while the brain looked for the 2B.
PAGE = PAGE.replace("ollama pull qwen3-vl:8b", f"ollama pull {model_defaults.DEFAULT_MODEL}")
