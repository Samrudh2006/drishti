"""The first-run page: one screen, three answers, no reading required.

Served by the client on this PC only, at a random path, and opened once. It is
written the same way the phone page is: no framework, no build step and no
external asset, because the machine it loads on may have no internet at all and
a CDN link would be a page that never finishes loading.

Every state on it is read back from the server. The model line is a reading, the
phone line is a reading, and the first task is the session's own record of what
it did, so nothing on this page says something happened that did not.
"""

from __future__ import annotations

PAGE = """<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="theme-color" content="#0e1116">
<title>Drishti: first run</title>
<style>
  :root { color-scheme: dark; --ink:#0e1116; --card:#171c24; --line:#242c38; --text:#e8edf4;
          --dim:#8b97a8; --accent:#5ee0c8; --warn:#ffb454; --bad:#ff6b6b; --code:#0f141b; }
  * { box-sizing: border-box; -webkit-tap-highlight-color: transparent; }
  html, body { margin:0; background:var(--ink); color:var(--text);
    font: 16px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
  body { padding: 40px 20px 56px; max-width: 780px; margin: 0 auto; }
  header { display:flex; align-items:center; gap:12px; margin-bottom: 26px; }
  .eye { width:30px; height:30px; border-radius:50%; border:2px solid var(--accent); position:relative; flex:0 0 auto; }
  .eye::after { content:""; position:absolute; inset:8px; border-radius:50%; background:var(--accent); }
  h1 { font-size:19px; font-weight:600; margin:0; letter-spacing:.2px; }
  #chip { margin-left:auto; font-size:13px; color:var(--dim); border:1px solid var(--line);
    border-radius:999px; padding:4px 12px; }
  #chip.on { color:var(--accent); border-color:#2a4a45; }
  .card { background:var(--card); border:1px solid var(--line); border-radius:16px; padding:22px 22px 20px; margin-bottom:14px; }
  .card h2 { font-size:15px; font-weight:600; margin:0 0 4px; letter-spacing:.2px; }
  .card .sub { color:var(--dim); font-size:14px; margin:0 0 14px; }
  .keys { display:flex; gap:8px; align-items:center; margin: 2px 0 16px; flex-wrap:wrap; }
  kbd { font: 600 15px/1 ui-monospace, SFMono-Regular, Menlo, monospace; background:#0f141b; color:var(--text);
    border:1px solid #2c3543; border-bottom-width:3px; border-radius:9px; padding:11px 14px; }
  .keys .plus { color:var(--dim); font-size:13px; }
  .lead { font-size:26px; line-height:1.25; font-weight:600; letter-spacing:-.2px; margin:0 0 10px; }
  .example { color:var(--dim); font-size:15px; margin:0; }
  #herostatus { margin:14px 0 0; font-size:15px; font-weight:600; color:var(--accent); }
  #herostatus.bad { color:var(--warn); font-weight:500; }
  ul.rows { list-style:none; margin:0; padding:0; }
  ul.rows li { border-top:1px solid var(--line); }
  ul.rows li:first-child { border-top:0; }
  .row { display:flex; align-items:center; gap:12px; width:100%; text-align:left; background:none;
    color:var(--text); font:inherit; padding:13px 2px; border:0; border-radius:10px; cursor:pointer; }
  .row:hover, .row:focus-visible { background:#1d232c; outline:none; }
  .rowname { font-weight:600; font-size:14.5px; }
  .rowvalue { margin-left:auto; color:var(--dim); font-size:13.5px; text-align:right;
    max-width:58%; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
  .gear { color:var(--dim); font-size:15px; }
  .close { margin-left:8px; padding:6px 11px; font-size:16px; line-height:1; }
  .check { list-style:none; margin:16px 0 0; padding:0; }
  .check li { display:flex; gap:10px; align-items:flex-start; padding:7px 0; font-size:14.5px;
    border-top:1px solid var(--line); }
  .check .mark { width:18px; flex:0 0 auto; color:var(--dim); font-weight:700; }
  .check .mark.on { color:var(--accent); }
  .check .why { display:block; color:var(--dim); font-size:13px; margin-top:1px; }
  #machine { color:var(--warn); font-size:13px; margin-top:10px; white-space:pre-wrap; }
  .example b { color:var(--text); font-weight:500; }
  .status { display:flex; gap:10px; align-items:flex-start; padding:12px 14px; border-radius:12px;
    background:var(--code); border:1px solid var(--line); margin-bottom:14px; }
  .dot { width:9px; height:9px; border-radius:50%; background:var(--warn); margin-top:7px; flex:0 0 auto; }
  .dot.ok { background:var(--accent); }
  .status .label { font-weight:600; font-size:15px; }
  .status .detail { color:var(--dim); font-size:13.5px; }
  ol.steps { list-style:none; margin:0 0 6px; padding:0; counter-reset:s; }
  ol.steps li { position:relative; padding:0 0 12px 34px; font-size:14.5px; color:var(--text); }
  ol.steps li::before { counter-increment:s; content:counter(s); position:absolute; left:0; top:1px;
    width:22px; height:22px; border-radius:50%; background:#202834; color:var(--dim);
    font: 600 12px/22px ui-monospace, Menlo, monospace; text-align:center; }
  ol.steps li .note { display:block; color:var(--dim); font-size:13px; margin-top:2px; }
  .row { display:flex; gap:8px; align-items:stretch; margin: 2px 0 12px; }
  code { font: 13.5px/1.4 ui-monospace, SFMono-Regular, Menlo, monospace; background:var(--code); color:#d9e6f2;
    border:1px solid var(--line); border-radius:9px; padding:10px 12px; flex:1; overflow-x:auto; white-space:nowrap; }
  a { color:var(--accent); text-decoration:none; border-bottom:1px solid #2a4a45; }
  button { font:inherit; font-weight:600; border:0; border-radius:11px; padding:11px 16px; background:var(--accent);
    color:#06221d; cursor:pointer; }
  button:disabled { opacity:.4; cursor:default; }
  button.ghost { background:transparent; color:var(--text); border:1px solid var(--line); }
  button.small { padding:9px 13px; font-size:13.5px; }
  textarea { width:100%; min-height:64px; resize:vertical; background:var(--code); color:var(--text);
    border:1px solid var(--line); border-radius:11px; padding:13px; font:inherit; }
  textarea:focus, button:focus-visible { outline:2px solid #2f6f66; outline-offset:1px; }
  input[type=password] { font:inherit; flex:1; background:var(--code); color:var(--text); border:1px solid var(--line);
    border-radius:11px; padding:11px 13px; }
  #bar { height:8px; background:#202834; border-radius:999px; overflow:hidden; margin:10px 0 6px; }
  #fill { height:100%; width:0%; background:var(--accent); transition:width .4s ease; }
  #pct { color:var(--dim); font-size:13px; }
  .muted { color:var(--dim); font-size:13px; }
  .hidden { display:none !important; }
  #said { margin-top:12px; font-size:14px; }
  #said li { display:flex; gap:10px; padding:6px 0; border-top:1px solid var(--line); list-style:none; }
  #said ul { margin:0; padding:0; }
  #said .st { margin-left:auto; color:var(--dim); font-size:12.5px; white-space:nowrap; }
  #said .st.done { color:var(--accent); }
  #note { color:var(--warn); font-size:13.5px; margin-top:10px; white-space:pre-wrap; }
  /* The disclosure is read line by line, so it keeps its own line breaks and wraps
     where the window ends rather than scrolling sideways. */
  #consentlines { white-space:pre-wrap; overflow-wrap:anywhere; font-size:12.5px;
    line-height:1.5; color:var(--dim); margin:8px 0 12px; padding:10px 12px;
    border-radius:10px; background:rgba(127,127,127,.08); }
  #note.bad { color:var(--bad); }
  #saved { color:var(--accent); font-size:13.5px; margin-top:10px; }
  footer { margin-top:22px; color:var(--dim); font-size:12.5px; display:flex; gap:14px; align-items:center; }
  footer .grow { flex:1; }
</style>

<header>
  <div class="eye"></div>
  <h1>Drishti</h1>
  <div id="chip">first run</div>
  <button class="ghost small close" id="panelclose" title="Close (Esc)" aria-label="Close">&#215;</button>
</header>

<!-- First when it is needed: the brain makes no picture of the screen until this is
     answered, so the question sits above everything else and does not go away by
     closing the page. -->
<div class="card hidden" id="card-consent">
  <h2>Before it looks at your screen</h2>
  <p class="sub">Drishti takes a picture of this screen when a task starts. This is what
     that picture and your microphone would go to, in its own words.</p>
  <pre id="consentlines"></pre>
  <div class="row">
    <button class="small" id="consentyes">Yes, look</button>
    <button class="ghost small" id="consentno">Not now</button>
    <span class="muted" style="align-self:center" id="consentnote"></span>
  </div>
</div>

<div class="card" id="practicecard">
  <h2>Start here: three minutes, no key needed</h2>
  <p class="sub">Hold the keys, say what you want, and watch it press the control you named - inside
     Drishti's own window. Nothing on your desktop is touched, and it needs no model.</p>
  <p class="sub"><b>This is the real thing:</b> a real control, found and pressed for real.</p>
  <div class="row"><button class="small" id="practice">Start practice</button>
    <span class="muted" style="align-self:center" id="practicenote"></span></div>
</div>

<!-- First on the panel, before anything is configured: the question in a person's first
     minute is "does this work", not "which provider do I want". -->
<div class="card" id="card-demo">
  <div class="row" style="padding:0">
    <button class="small" id="demo">Try it now, with the demo</button>
    <span class="muted" style="align-self:center"><b>This one is scripted, not a real model:</b> no key,
      no network, and it describes what it would do instead of clicking anything</span>
  </div>
</div>

<!-- The panel is a list of rows, each showing what it is set to. opensky's bar is this
     list and the upstream app puts its settings inside the same panel; both learned the same
     things, which is why the rows are here and the detail is behind them: a person asks
     "what is it set to" far more often than "change it", and nothing important may live
     behind a hover. -->
<div class="card" id="rows">
  <ul class="rows" id="rowlist">
    <li><button class="row" id="row-model" data-detail="card-model">
      <span class="rowname">Model</span><span class="rowvalue" id="modelvalue">checking&hellip;</span>
      <span class="gear" aria-hidden="true">&#9881;</span></button></li>
    <li><button class="row" id="row-phone" data-detail="card-phone">
      <span class="rowname">Phone</span><span class="rowvalue" id="pairvalue">not paired</span>
      <span class="gear" aria-hidden="true">&#9881;</span></button></li>
    <li><button class="row" id="row-hotkey" data-detail="card-hotkey">
      <span class="rowname">Hotkey</span><span class="rowvalue" id="hotkeyvalue">Ctrl + Alt + Space</span>
      <span class="gear" aria-hidden="true">&#9881;</span></button></li>
  </ul>
</div>

<div class="card hidden" id="card-hotkey">
  <h2>Hold these three keys</h2>
 (setup page: rows that answer what it is set to, and three ways out)
  <div class="keys" id="keys"><kbd>Ctrl</kbd><span class="plus">+</span><kbd>Alt</kbd><span class="plus">+</span><kbd>Space</kbd></div>
  <p class="lead">Hold those three keys, say what you want, then let go.</p>
  <p class="example">Say <b>&ldquo;open Notepad and type the shopping list&rdquo;</b>. It looks at the screen, then does it.
     Hold the keys again while it works to stop it.</p>
  <p id="herostatus">checking what this run can do&hellip;</p>
  <ul class="check" id="checklist"></ul>
  <div id="machine"></div>
</div>

<div class="card hidden" id="card-model">
  <h2>What it thinks with</h2>
  <p class="sub">Drishti never spends money. Both ways below are free.</p>
  <div class="status">
    <div class="dot" id="modeldot"></div>
    <div>
      <div class="label" id="modellabel">checking&hellip;</div>
      <div class="detail" id="modeldetail"></div>
    </div>
  </div>

  <div id="offer" class="hidden">
    <div class="row">
      <button class="small" id="uselocal">Use this model</button>
      <span class="muted" style="align-self:center">it is already on this machine</span>
    </div>
    <div id="saved" class="hidden"></div>
  </div>

  <div id="ways">
    <ol class="steps">
      <li><b>On this machine, nothing leaves it.</b>
        <span id="localhave" class="hidden">It is already running here. Press <b>Use this model</b> above,
          then close Drishti and open it again.</span>
        <span id="localinstall">
          <span id="localwhat">One free app, and the model this machine can run. About a minute to download.</span>
          <span class="row" style="margin:8px 0 0">
            <button class="small" id="download">Download the model</button>
            <a id="getollama" class="hidden" href="https://ollama.com/download" target="_blank" rel="noreferrer">Get Ollama first (free)</a>
          </span>
          <div id="progress" class="hidden"><div id="bar"><div id="fill"></div></div><span id="pct"></span></div>
          <span class="note" id="localnote"></span>
          <span class="note" id="localupgrade"></span>
        </span>
      </li>
      <li><b>A free key.</b>
        Make one at <a href="https://openrouter.ai/keys" target="_blank" rel="noreferrer">openrouter.ai/keys</a>, then paste it here:
        <span class="row" style="margin:8px 0 0"><input id="key" type="password" placeholder="sk-or-..." autocomplete="off" spellcheck="false">
        <button class="small" id="usekey">Use this key</button></span>
        <span class="note" id="keynote">Saved in your Windows user environment, which is where Drishti reads it. This page sends it nowhere.
          Drishti asks only for <code style="border:0;padding:0;background:none">:free</code> models; there is no paid fallback.</span>
      </li>
    </ol>
    <div class="row" style="margin-top:4px">
      <button class="ghost small" id="check">Check again</button>
    </div>
  </div>
</div>

<div class="card hidden" id="card-phone">
  <h2>Your phone</h2>
  <p class="sub">Same Wi-Fi, nothing else. Your phone shows the screen and says what to do; this PC does the work.</p>
  <div class="row"><button class="small" id="pair">Show the pairing code</button></div>
  <div id="phonebox" class="hidden">
    <ol class="steps">
      <li>On your phone, open <a id="phoneurl" href="#" target="_blank" rel="noreferrer">this address</a>.</li>
      <li>It shows six digits. Open <a id="consenturl" href="#" target="_blank" rel="noreferrer">the pairing page on this PC</a> and type them.</li>
    </ol>
    <div class="muted" id="phonestate"></div>
  </div>
</div>

<div class="card hidden" id="card-task">
  <h2>Your first task</h2>
  <p class="sub">Or type it here, if talking is not convenient yet.</p>
  <textarea id="ask" placeholder="open Notepad and type the shopping list"></textarea>
  <div class="row" style="margin-top:10px">
    <button id="run">Run it</button>
    <span class="muted" style="align-self:center" id="runwhy"></span>
  </div>
  <div id="note"></div>
  <div id="said"></div>
</div>

<footer>
  <span class="grow">This page is served on this PC only, at 127.0.0.1. It closes when a request has worked.</span>
  <button class="ghost small" id="done">Close for now</button>
</footer>

<script>
const BASE = location.pathname.replace(/\\/+$/, "");
const $ = (id) => document.getElementById(id);
let state = null;

function text(id, value) { const el = $(id); if (el) el.textContent = value; }

function renderKeys(keys) {
  const box = $("keys");
  box.innerHTML = "";
  keys.forEach((key, i) => {
    if (i) { const plus = document.createElement("span"); plus.className = "plus"; plus.textContent = "+"; box.appendChild(plus); }
    const k = document.createElement("kbd"); k.textContent = key; box.appendChild(k);
  });
}

function renderPractice(p) {
  // A reading, like the model line: the time is shown because a practice finished, not
  // because the page offers one. A practice that was abandoned leaves no number here.
  $("practicecard").classList.toggle("hidden", !p.available);
  if (!p.available) return;
  $("practice").textContent = p.done ? "Practice again" : "Start practice";
  if (p.done && p.seconds_install_to_first_task !== null && p.seconds_install_to_first_task !== undefined) {
    text("practicenote", "done: " + p.seconds_install_to_first_task + " s from install to your first finished task");
  } else if (p.done) {
    text("practicenote", "done. The next thing is a model, below.");
  } else {
    text("practicenote", "no key, no network, no permission");
  }
}

function renderModel(m) {
  $("modeldot").className = "dot" + (m.ready ? " ok" : "");
  text("modellabel", m.label);
  text("modeldetail", m.detail);
  $("ways").classList.toggle("hidden", m.ready);
  const offer = m.offer && m.kind !== "local";
  $("offer").classList.toggle("hidden", !offer);
  $("localhave").classList.toggle("hidden", !offer);
  $("localinstall").classList.toggle("hidden", !!offer);
  if (offer) $("uselocal").dataset.spec = m.offer;
  $("run").disabled = !m.ready;
  text("runwhy", m.ready ? "" : (m.offer ? "the model above is not selected yet" : "a model is needed first, above"));
}

function renderPhone(p) {
  const box = $("phonebox");
  if (!p.started) { box.classList.add("hidden"); return; }
  box.classList.remove("hidden");
  $("pair").textContent = "Pairing is on";
  $("pair").disabled = true;
  if (p.url) { $("phoneurl").textContent = p.url; $("phoneurl").href = p.url; }
  if (p.consent) { $("consenturl").textContent = "the pairing page on this PC"; $("consenturl").href = p.consent; }
  text("phonestate", p.paired ? ("Paired: " + (p.label || "your phone")) : (p.error || "waiting for your phone"));
}

function openDetail(id) {
  ["card-model", "card-phone", "card-hotkey", "card-task"].forEach((card) => {
    const el = $(card);
    if (el) el.classList.toggle("hidden", card !== id);
  });
  const wanted = $(id);
  if (wanted) wanted.scrollIntoView({block: "nearest", behavior: "smooth"});
}

document.querySelectorAll(".row").forEach((row) => {
  row.onclick = () => openDetail(row.dataset.detail);
});

function closePanel() {
  // The panel is a window in the app now, so closing means asking the page to close.
  try { window.close(); } catch (e) { /* a tab that refuses is still dismissable */ }
  document.body.classList.add("hidden");
}

$("panelclose").onclick = closePanel;
document.addEventListener("keydown", (event) => { if (event.key === "Escape") closePanel(); });
document.addEventListener("mousedown", (event) => {
  // A click anywhere outside the panel's cards closes it: opensky had to fix people
  // getting stuck inside their own panel, and the fix is that anywhere-else works.
  const inside = event.target.closest && event.target.closest(".card, header, footer");
  if (!inside) closePanel();
});

function renderSteps(steps) {
  const box = $("checklist");
  box.innerHTML = "";
  (steps || []).forEach((step) => {
    const li = document.createElement("li");
    const mark = document.createElement("span");
    mark.className = "mark" + (step.done ? " on" : "");
    mark.textContent = step.done ? "\u2713" : "\u2022";
    const body = document.createElement("span");
    const title = document.createElement("b");
    title.textContent = step.title || "";
    body.appendChild(title);
    if (step.evidence) {
      const why = document.createElement("span");
      why.className = "why";
      why.textContent = step.evidence;
      body.appendChild(why);
    }
    li.appendChild(mark);
    li.appendChild(body);
    box.appendChild(li);
  });
}

function renderMachine(m) {
  const box = $("machine");
  if (!m || m.ready) { box.textContent = ""; return; }
  box.textContent = "This machine is missing: " + (m.missing || []).join("; ");
}

function renderTask(t) {
  const box = $("said");
  box.innerHTML = "";
  if (!t || !t.tasks || !t.tasks.length) return;
  const ul = document.createElement("ul");
  t.tasks.slice(-4).forEach((task) => {
    const li = document.createElement("li");
    const name = document.createElement("span"); name.textContent = task.title || "(no title)";
    const st = document.createElement("span"); st.className = "st " + (task.state || ""); st.textContent = task.state || "";
    li.appendChild(name); li.appendChild(st); ul.appendChild(li);
  });
  box.appendChild(ul);
  if (t.said && t.said.length) {
    const said = document.createElement("div");
    said.className = "muted";
    said.style.marginTop = "8px";
    said.textContent = t.said.slice(-2).join(" ");
    box.appendChild(said);
  }
}

function renderLocal(l, pull) {
  if (!l) return;
  const name = (l.spec || "").split(":").slice(-1)[0];
  const what = $("localwhat");
  const size = l.gb ? (l.gb + " GB") : "";
  if (l.installed) {
    $("getollama").classList.add("hidden");
    $("download").classList.remove("hidden");
    $("download").textContent = l.has ? "Use this model" : ("Download " + name + (size ? " (" + size + ")" : ""));
    what.textContent = (l.why ? (name + " is what this machine can run: " + l.why) : (name + " is the model this machine can run."))
      + (l.has || !size ? "" : (" It downloads " + size + " once, and nothing downloads it until you press."));
  } else {
    // No Ollama on this machine: one link, and no terminal.
    $("download").classList.add("hidden");
    $("getollama").classList.remove("hidden");
    what.textContent = name + " needs the free Ollama app" + (size ? (" (then " + size + " to download)") : "")
      + ": install it, come back to this tab, and press Check again.";
  }
  const running = pull && pull.state === "running";
  $("progress").classList.toggle("hidden", !running);
  if (running) {
    $("fill").style.width = (pull.percent || 0) + "%";
    $("pct").textContent = (pull.percent || 0) + "%" + ((pull.last && pull.last.length) ? " - " + pull.last[pull.last.length - 1] : "");
    $("download").disabled = true;
  } else {
    $("download").disabled = false;
    if (pull && pull.state === "done") $("localnote").textContent = "Downloaded. Press Check again, then Use this model.";
    else if (pull && pull.state === "failed") $("localnote").textContent = pull.error || "the download stopped";
    else $("localnote").textContent = "";
  }
  // The larger model is offered with its price. A person on a machine with a graphics
  // card can have it; a person without would pay 6 GB and a minute a step, so it is
  // never downloaded by itself and the number is on the page before the press.
  const up = l.upgrade || null;
  const more = $("localupgrade");
  if (more) {
    more.textContent = (up && up.spec && l.has)
      ? ("A larger model is also offered: " + up.model + ", " + up.gb + " GB to download, " + up.why + ". Nothing downloads it unless you press.")
      : "";
  }
}

function render(s) {
  state = s;
  renderKeys(s.hotkey || []);
  renderSteps(s.steps);
  renderMachine(s.machine);
  // Three states, one sentence each: the hero must not say "no model" over a card
  // that has just found one.
  const status = $("herostatus");
  const pr = s.practice || {available: false};
  status.className = "";
  if (s.complete) {
    // The run has a request that worked. Saying anything else here is the page
    // telling someone to keep setting up after it already works.
    status.textContent = "It works: " + (s.steps.find((step) => step.key === "first-task") || {}).evidence +
      ". Close this page and use it.";
  } else if (s.model.ready) {
    status.textContent = "Ready. Hold the keys and say what you want.";
  } else if (pr.available && !pr.done) {
    // Not the same sentence as "nothing can run yet": the practice runs now, and saying
    // otherwise directly under a card that offers it would be the page arguing with itself.
    status.className = "bad";
    status.textContent = "Practice works now and needs nothing. A real task needs a model to " +
      "think with, and the card below has two free ways.";
  } else if (s.model.offer) {
    status.className = "bad";
    status.textContent = "There is a local model on this machine, but Drishti is not set to use it yet: " +
      "press Use this model below, then reopen Drishti. Until then a task would fail.";
  } else {
    status.className = "bad";
    status.textContent = "Nothing can run yet: it has no model to think with, so a task would fail. " +
      "The card below has two free ways, and either one takes a couple of minutes.";
  }
  if (s.mode === "drive") {
    status.textContent += " This run acts on the screen in front of you while you watch.";
  }
  renderConsent(s.consent);
  renderPractice(pr);
  renderModel(s.model);
  text("modelvalue", s.model && s.model.ready ? (s.model.label || "ready") : "not set");
  text("pairvalue", s.phone && s.phone.paired ? ("paired: " + (s.phone.label || "your phone"))
    : (s.phone && s.phone.started ? "waiting for your phone" : "not paired"));
  text("hotkeyvalue", (s.hotkey || []).join(" + "));
  renderLocal(s.local, s.pull);
  renderPhone(s.phone);
  renderTask(s.task);
  // The button says what it does. It closes the page; it does not finish setup,
  // which only a request that worked can do.
  const done = $("done");
  if (s.closed) { done.textContent = "Closed"; done.disabled = true; }
  else { done.textContent = s.complete ? "Done" : "Close for now"; done.disabled = false; }
  $("chip").className = s.complete ? "on" : (s.model.ready ? "on" : "");
  text("chip", s.complete ? "working" : (s.model.ready ? "ready" : "first run"));
}

function renderConsent(c) {
  // The brain asked and is waiting: the card stays until the person answers, because
  // closing the page is not an answer and nothing has been looked at yet.
  const needed = !!(c && c.needed);
  $("card-consent").classList.toggle("hidden", !needed);
  if (needed) $("consentlines").textContent = (c.lines || []).join("\\n");
}

async function load() {
  try {
    const r = await fetch(BASE + "/api/state", {cache: "no-store"});
    if (r.ok) render(await r.json());
  } catch (e) { /* the page outlives nothing; the next poll tries again */ }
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

$("consentyes").onclick = async () => {
  $("consentyes").disabled = true;
  const data = await post("/api/consent", {approved: true});
  $("consentyes").disabled = false;
  $("consentnote").textContent = data.answered
    ? "Thank you. Say what you want and it looks at the screen once the task starts."
    : "That question is not open any more.";
};

$("consentno").onclick = async () => {
  const data = await post("/api/consent", {approved: false});
  $("consentnote").textContent = data.answered
    ? "Nothing was looked at. It asks again the next time it needs to."
    : "That question is not open any more.";
};

$("practice").onclick = () => { location.href = BASE + "/practice"; };

$("check").onclick = async () => { $("check").disabled = true; await post("/api/check"); $("check").disabled = false; };

$("uselocal").onclick = async () => {
  const spec = $("uselocal").dataset.spec || "";
  const data = await post("/api/use-local", {spec});
  const saved = $("saved");
  saved.classList.remove("hidden");
  saved.textContent = data.saved
    ? ("Saved to " + data.path + ". Close Drishti and open it again, and this line turns green.")
    : ("Could not save it: " + (data.error || "no reason given"));
};

$("pair").onclick = async () => { $("pair").disabled = true; await post("/api/phone"); };

$("run").onclick = async () => {
  const ask = $("ask").value.trim();
  const note = $("note");
  note.className = "";
  if (!ask) { note.textContent = "Say what you want it to do first."; return; }
  $("run").disabled = true;
  const data = await post("/api/say", {text: ask});
  if (!data.accepted) { note.className = "bad"; note.textContent = data.error || "it was not accepted"; }
  else { note.textContent = "Sent. What it does shows up below as it happens."; $("ask").value = ""; }
  $("run").disabled = false;
};

document.querySelectorAll("[data-copy]").forEach((button) => {
  button.onclick = async () => {
    const source = $(button.dataset.copy);
    try { await navigator.clipboard.writeText(source.textContent); button.textContent = "Copied"; }
    catch (e) { button.textContent = "Select it"; }
    setTimeout(() => { button.textContent = "Copy"; }, 1600);
  };
});

$("download").onclick = async () => {
  $("download").disabled = true;
  const data = await post("/api/pull");
  if (!data.started) { $("localnote").textContent = data.error || "the download did not start"; $("download").disabled = false; }
};

$("demo").onclick = async () => {
  const data = await post("/api/use-demo");
  const note = $("machine");
  note.textContent = data.saved
    ? "The demo is on. Close Drishti and open it again, then hold the keys and say something: it will follow a fixed script and click nothing."
    : (data.error || "the demo could not be saved");
};

$("usekey").onclick = async () => {
  const data = await post("/api/use-key", {key: $("key").value});
  const note = $("keynote");
  if (data.saved) {
    $("key").value = "";
    note.textContent = "Saved as " + data.env + ". Close Drishti and open it again, and the line above turns green.";
  } else {
    note.textContent = data.error || "the key was not saved";
  }
};

$("done").onclick = async () => {
  const data = await post("/api/done");
  $("done").disabled = true;
  if (data.done) { $("done").textContent = "Closed"; return; }
  $("done").textContent = "Closed for now";
  const note = $("machine");
  note.textContent = "Not finished yet: " + (data.blocked_by || "a request that worked") +
    ". This page opens again next time, at that step.";
};

load();
setInterval(load, 1500);
</script>
</html>
"""
