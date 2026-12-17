"""The page a phone opens: one box to type in, the state of the run, the screen.

No build step, no framework and no external asset: it is served by the PC on the
local network, often with no internet at all, so a CDN link would be a page that
does not load. Everything is inline.
"""

from __future__ import annotations

PAGE = """<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#0e1116">
<title>Drishti</title>
<style>
  :root { color-scheme: dark; --ink:#0e1116; --card:#171c24; --line:#242c38; --text:#e8edf4;
          --dim:#8b97a8; --accent:#5ee0c8; --warn:#ffb454; --bad:#ff6b6b; }
  * { box-sizing: border-box; -webkit-tap-highlight-color: transparent; }
  html, body { margin:0; background:var(--ink); color:var(--text);
    font: 16px/1.45 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
  body { padding: 14px 14px calc(18px + env(safe-area-inset-bottom)); max-width: 560px; margin: 0 auto; }
  header { display:flex; align-items:center; gap:10px; margin: 2px 0 14px; }
  .eye { width:26px; height:26px; border-radius:50%; border:2px solid var(--accent); position:relative; flex:0 0 auto; }
  .eye::after { content:""; position:absolute; inset:7px; border-radius:50%; background:var(--accent); }
  h1 { font-size:17px; font-weight:600; margin:0; letter-spacing:.2px; }
  #word { margin-left:auto; font-size:13px; color:var(--dim); border:1px solid var(--line);
    border-radius:999px; padding:4px 11px; }
  #word.on { color:var(--accent); border-color:#2a4a45; }
  .card { background:var(--card); border:1px solid var(--line); border-radius:14px; padding:14px; margin-bottom:12px; }
  .row { display:flex; gap:8px; }
  textarea { flex:1; min-height:52px; max-height:130px; resize:none; background:#0f141b; color:var(--text);
    border:1px solid var(--line); border-radius:11px; padding:13px; font:inherit; }
  textarea:focus, input:focus { outline:2px solid #2f6f66; outline-offset:1px; }
  button { font:inherit; font-weight:600; border:0; border-radius:11px; padding:13px 16px; background:var(--accent);
    color:#06221d; }
  button:disabled { opacity:.45; }
  button.ghost { background:transparent; color:var(--dim); border:1px solid var(--line); }
  #screen { width:100%; border-radius:12px; border:1px solid var(--line); display:block; background:#000;
    aspect-ratio: 3/2; object-fit: contain; cursor: zoom-in; }
  #screen.full { position:fixed; inset:0; width:100vw; height:100vh; z-index:9; border:0; border-radius:0;
    background:#000; object-fit:contain; cursor: zoom-out; }
  #screenwrap { position:relative; }
  #screenwrap .tag { position:absolute; left:8px; bottom:8px; font-size:11px; color:var(--dim);
    background:#000a; padding:2px 7px; border-radius:6px; }
  ul { list-style:none; margin:0; padding:0; }
  li { display:flex; gap:10px; align-items:baseline; padding:7px 0; border-top:1px solid var(--line); font-size:14px; }
  li:first-child { border-top:0; }
  li .s { margin-left:auto; font-size:12px; color:var(--dim); white-space:nowrap; }
  li .s.done { color:var(--accent); } li .s.failed, li .s.stopped { color:var(--warn); }
  .muted { color:var(--dim); font-size:13px; }
  #note { color:var(--warn); font-size:13px; margin-top:10px; white-space:pre-wrap; }
  #note.bad, #senderr { color:var(--bad); font-size:13px; margin-top:10px; white-space:pre-wrap; }
  .hidden { display:none !important; }
  #code { font:600 40px/1.1 ui-monospace, SFMono-Regular, Menlo, monospace; letter-spacing:.28em;
    text-align:center; margin:4px 0 10px; padding:14px 0 14px .28em; border:1px dashed var(--line);
    border-radius:12px; background:#0f141b; color:var(--text); }
  #code.waiting { color:var(--dim); }
  #consentline { text-align:center; }
  #consenturl { color:var(--accent); font-family:ui-monospace, Menlo, monospace; }
</style>
<header><div class="eye"></div><h1>Drishti</h1><span id="word">Not connected</span></header>

<section id="pair" class="card">
  <p class="muted" style="margin:0 0 6px">Type this code on the PC to let this phone in. There is nowhere on this page to type it, on purpose.</p>
  <div id="code" class="waiting" aria-label="pairing code">------</div>
  <p class="muted" id="consentline">On the PC, open <b id="consenturl">127.0.0.1:8787/consent</b> and type it there.</p>
  <div id="pairerr" class="muted">waiting for the PC</div>
</section>

<section id="app" class="hidden">
  <div class="card">
    <div id="screenwrap"><img id="screen" alt="The PC screen"><span class="tag" id="screentag">live from the PC</span></div>
  </div>
  <div class="card">
    <div class="row">
      <textarea id="say" placeholder="What should the PC do?" rows="2"></textarea>
      <button id="send">Send</button>
    </div>
    <div class="row" style="margin-top:8px">
      <button id="stop" class="ghost" style="flex:1">Stop this run</button>
      <button id="pause" class="ghost" style="flex:1">Pause</button>
    </div>
    <div class="row" style="margin-top:8px">
      <button id="revoke" class="ghost" style="flex:1;color:var(--bad);border-color:#4a2a2a">Revoke all phones</button>
    </div>
    <div id="pausednote" class="hidden" style="color:var(--warn);font-size:13px;margin-top:8px">
      Paused at the PC. Nothing new starts until you press Resume.
    </div>
    <div id="senderr" class="hidden"></div>
    <div id="note" class="hidden"></div>
  </div>
  <div class="card hidden" id="askcard">
    <p style="margin:0 0 10px">The PC is waiting for you: <b id="asktext"></b></p>
    <div class="row">
      <button id="allow" style="flex:1">Allow</button>
      <button id="deny" class="ghost" style="flex:1">No</button>
    </div>
  </div>
  <div class="card">
    <ul id="tasks"><li class="muted">No task yet.</li></ul>
  </div>
  <p class="muted" style="margin:2px 4px 0" id="where"></p>
</section>

<script>
const $ = (id) => document.getElementById(id);
const WORD = { "": "Ready", Listening: "Listening", Thinking: "Thinking", Working: "Working" };
let seq = 0, seenWord = "";

async function api(path, body) {
  const r = await fetch(path, {
    method: body ? "POST" : "GET",
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
    credentials: "same-origin",
  });
  let data = null;
  try { data = await r.json(); } catch (e) { data = {}; }
  if (!r.ok) throw new Error((data && data.error) || ("HTTP " + r.status));
  return data;
}

function show(authed) {
  $("pair").classList.toggle("hidden", authed);
  $("app").classList.toggle("hidden", !authed);
}

function paint(state) {
  const label = state.label || "";
  const w = WORD[label] || label;
  $("word").textContent = w || "Ready";
  $("word").classList.toggle("on", !!label);
  const tasks = state.tasks || [];
  if (!tasks.length) { $("tasks").innerHTML = '<li class="muted">No task yet.</li>'; }
  else {
    $("tasks").innerHTML = tasks.slice(-6).reverse().map((t) => {
      const s = String(t.state || "");
      const note = (t.notes && t.notes.length) ? " - " + t.notes[t.notes.length - 1] : "";
      return '<li><span>' + esc(t.title) + note + '</span><span class="s ' + esc(s) + '">' + esc(s) + '</span></li>';
    }).join("");
  }
  const asks = state.asks || [];
  $("askcard").classList.toggle("hidden", !asks.length);
  if (asks.length) { $("asktext").textContent = asks[0].summary; $("allow").dataset.id = asks[0].confirm_id; $("deny").dataset.id = asks[0].confirm_id; }
  const paused = !!state.paused;
  $("pause").textContent = paused ? "Resume" : "Pause";
  $("pausednote").classList.toggle("hidden", !paused);
  $("send").disabled = paused;
  const note = state.note || "";
  $("note").textContent = note;
  $("note").classList.toggle("hidden", !note);
  $("note").classList.toggle("bad", !!state.bad);
  if (state.seq && state.seq !== seq) {
    seq = state.seq;
    $("screen").src = "/api/screen?seq=" + seq + "&t=" + Date.now();
  }
  $("screentag").textContent = state.mode ? ("live from the PC - " + state.mode) : "live from the PC";
  $("where").textContent = state.where ? ("connected to " + state.where + " over your network") : "";
}

function esc(s) { return String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])); }

async function tick() {
  try {
    const state = await api("/api/state");
    show(true);
    paint(state);
  } catch (e) {
    if (String(e.message).includes("pair")) { show(false); askForCode(); }
    else { $("word").textContent = "No brain"; $("note").textContent = e.message; $("note").classList.remove("hidden"); $("note").classList.add("bad"); }
  }
}

let asking = false;
async function askForCode() {
  // One ask at a time: two in flight would retire the code the person is reading.
  if (asking) return;
  asking = true;
  try {
    const r = await api("/api/ask", {});
    if (r.state === "paired") { show(true); tick(); return; }
    if (r.code) { $("code").textContent = r.code; $("code").classList.remove("waiting"); }
    if (r.consent) $("consenturl").textContent = r.consent;
    $("pairerr").textContent = "waiting for the PC";
  } catch (e) { $("pairerr").textContent = e.message; }
  finally { asking = false; }
}

async function send() {
  const text = $("say").value.trim();
  if (!text) return;
  $("send").disabled = true;
  $("senderr").classList.add("hidden");
  try {
    const res = await api("/api/say", { text });
    if (res && res.accepted === false) throw new Error(res.error || "the PC did not take that");
    $("say").value = "";
  } catch (e) {
    $("senderr").textContent = e.message;
    $("senderr").classList.remove("hidden");
  } finally { $("send").disabled = false; tick(); }
}
$("send").onclick = send;
$("screen").onclick = () => $("screen").classList.toggle("full");
$("say").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } });
$("stop").onclick = async () => { try { await api("/api/stop", {}); } catch (e) {} tick(); };
$("pause").onclick = async () => {
  const paused = $("pause").textContent === "Resume";
  try { await api(paused ? "/api/resume" : "/api/pause", {}); }
  catch (e) { $("senderr").textContent = e.message; $("senderr").classList.remove("hidden"); }
  tick();
};
$("revoke").onclick = async () => {
  if (!confirm("Revoke every phone? This one stops being a way in, and the PC has to let it in again.")) return;
  try { await api("/api/revoke", {}); } catch (e) { $("senderr").textContent = e.message; $("senderr").classList.remove("hidden"); }
  show(false); askForCode(); tick();
};
async function answer(approved) {
  const id = $("allow").dataset.id;
  if (!id) return;
  try { await api("/api/confirm", { confirm_id: id, approved }); }
  catch (e) { $("senderr").textContent = e.message; $("senderr").classList.remove("hidden"); }
  tick();
}
$("allow").onclick = () => answer(true);
$("deny").onclick = () => answer(false);

askForCode();
tick();
setInterval(tick, 900);
setInterval(() => { if ($("app").classList.contains("hidden")) askForCode(); }, 2000);
</script>
</html>
"""

CONSENT = """<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Drishti - let a phone in</title>
<style>
  :root { color-scheme: dark; --ink:#0e1116; --card:#171c24; --line:#242c38; --text:#e8edf4;
          --dim:#8b97a8; --accent:#5ee0c8; }
  * { box-sizing: border-box; }
  body { margin:0; min-height:100vh; display:grid; place-items:center; background:var(--ink); color:var(--text);
    font:16px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; padding:20px; }
  main { width:100%; max-width:440px; background:var(--card); border:1px solid var(--line); border-radius:16px; padding:22px; }
  h1 { font-size:19px; margin:0 0 4px; }
  p { color:var(--dim); font-size:14px; margin:0 0 14px; }
  input { width:100%; background:#0f141b; color:var(--text); border:1px solid var(--line); border-radius:12px;
    padding:16px; font:600 26px/1 ui-monospace, Menlo, monospace; letter-spacing:.4em; text-align:center; }
  input:focus { outline:2px solid #2f6f66; outline-offset:1px; }
  button { width:100%; margin-top:12px; font:600 16px/1 inherit; border:0; border-radius:12px; padding:15px;
    background:var(--accent); color:#06221d; }
  .foot { color:var(--dim); font-size:12px; margin-top:14px; }
</style>
<main>
  <h1>Let a phone in</h1>
  <p>Type the six digits the phone is showing. This page is served by this PC to this PC: nothing here
     is reachable from the network, and the code is never in a link.</p>
  <form method="post" action="/api/consent">
    <input name="code" inputmode="numeric" autocomplete="one-time-code" maxlength="6" placeholder="000000" autofocus>
    <button>Let this phone in</button>
  </form>
  <p class="foot">If you did not just open Drishti on a phone, close this tab.</p>
</main>
</html>
"""
