"""Drishti Studio web UI: unified desktop control center served locally.

Zero external assets or CDN dependencies so it loads instantaneously offline
and inside pywebview/WebView2 or any browser.
"""

from __future__ import annotations

STUDIO_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Drishti Studio</title>
<style>
  :root {
    --bg: #0b0e14;
    --panel: #121722;
    --panel-2: #181f2e;
    --border: rgba(255, 255, 255, 0.08);
    --text: #eef2f7;
    --muted: #8b95a8;
    --accent: #e9a13b;
    --accent-soft: rgba(233, 161, 59, 0.14);
    --live: #2dd4bf;
    --live-soft: rgba(45, 212, 191, 0.14);
    --danger: #f87171;
    --danger-soft: rgba(248, 113, 113, 0.14);
    --radius: 14px;
    --mono: "Cascadia Mono", "JetBrains Mono", "SFMono-Regular", Consolas, monospace;
    --sans: -apple-system, BlinkMacSystemFont, "Segoe UI", Inter, Roboto, sans-serif;
  }
  * { box-sizing: border-box; }
  html, body {
    margin: 0;
    height: 100%;
    background: var(--bg);
    color: var(--text);
    font: 14px/1.5 var(--sans);
    overflow: hidden;
  }
  body::before {
    content: "";
    position: fixed;
    inset: 0;
    pointer-events: none;
    background:
      radial-gradient(900px 420px at 18% -10%, rgba(233, 161, 59, 0.12), transparent 70%),
      radial-gradient(700px 420px at 85% 0%, rgba(45, 212, 191, 0.08), transparent 70%);
    z-index: 0;
  }
  .app {
    position: relative;
    z-index: 1;
    display: flex;
    flex-direction: column;
    height: 100vh;
  }
  header {
    display: flex;
    align-items: center;
    gap: 14px;
    padding: 12px 20px;
    border-bottom: 1px solid var(--border);
    background: rgba(11, 14, 20, 0.85);
    backdrop-filter: blur(12px);
  }
  .brand {
    display: flex;
    align-items: center;
    gap: 10px;
    font-weight: 700;
    font-size: 16px;
    letter-spacing: -0.01em;
  }
  .brand-dot {
    width: 11px;
    height: 11px;
    border-radius: 50%;
    background: var(--accent);
    box-shadow: 0 0 12px var(--accent);
  }
  .version {
    font: 500 11px/1 var(--mono);
    color: var(--muted);
    background: var(--panel-2);
    border: 1px solid var(--border);
    padding: 4px 8px;
    border-radius: 999px;
  }
  .spacer { flex: 1; }
  .pill-btn {
    display: inline-flex;
    align-items: center;
    gap: 8px;
    padding: 7px 13px;
    border-radius: 999px;
    border: 1px solid var(--border);
    background: var(--panel-2);
    color: var(--text);
    font: 600 12.5px/1 var(--sans);
    cursor: pointer;
    transition: all 0.15s ease;
  }
  .pill-btn:hover { border-color: rgba(255, 255, 255, 0.22); }
  .mode-btn.live {
    background: var(--live-soft);
    border-color: rgba(45, 212, 191, 0.45);
    color: var(--live);
  }
  .mode-btn.dry {
    background: var(--accent-soft);
    border-color: rgba(233, 161, 59, 0.4);
    color: var(--accent);
  }
  .dot-ind {
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: currentColor;
  }
  main {
    flex: 1;
    min-height: 0;
    display: grid;
    grid-template-columns: 1.25fr 0.95fr;
    gap: 16px;
    padding: 16px 20px;
  }
  @media (max-width: 900px) {
    main { grid-template-columns: 1fr; overflow-y: auto; }
    html, body { overflow: auto; }
  }
  .col {
    display: flex;
    flex-direction: column;
    min-height: 0;
    gap: 14px;
  }
  .card {
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    display: flex;
    flex-direction: column;
    min-height: 0;
    overflow: hidden;
  }
  .card-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 12px 16px;
    border-bottom: 1px solid var(--border);
    font-weight: 600;
    font-size: 13px;
    color: var(--muted);
    text-transform: uppercase;
    letter-spacing: 0.06em;
  }
  .composer {
    padding: 14px 16px;
    gap: 10px;
  }
  .input-row {
    display: flex;
    gap: 10px;
  }
  textarea#prompt {
    flex: 1;
    resize: none;
    min-height: 48px;
    max-height: 120px;
    background: var(--panel-2);
    color: var(--text);
    border: 1px solid var(--border);
    border-radius: 11px;
    padding: 12px 14px;
    font: 14px/1.4 var(--sans);
    outline: none;
  }
  textarea#prompt:focus { border-color: var(--accent); }
  .btn {
    border: 0;
    border-radius: 11px;
    padding: 0 18px;
    font: 600 13.5px/1 var(--sans);
    cursor: pointer;
    transition: transform 0.1s ease, opacity 0.15s ease;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 6px;
  }
  .btn:active { transform: scale(0.98); }
  .btn-primary { background: var(--accent); color: #111; }
  .btn-primary:disabled { opacity: 0.45; cursor: not-allowed; }
  .btn-danger { background: var(--danger); color: #111; }
  .btn-ghost {
    background: var(--panel-2);
    color: var(--text);
    border: 1px solid var(--border);
    padding: 7px 12px;
    font-size: 12px;
  }
  .chips {
    display: flex;
    flex-wrap: wrap;
    gap: 7px;
  }
  .chip {
    background: var(--panel-2);
    border: 1px solid var(--border);
    color: var(--muted);
    border-radius: 999px;
    padding: 5px 11px;
    font-size: 12px;
    cursor: pointer;
  }
  .chip:hover { color: var(--text); border-color: rgba(255, 255, 255, 0.2); }
  .feed-card { flex: 1; }
  #feed {
    flex: 1;
    overflow-y: auto;
    padding: 14px 16px;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  .ev {
    background: var(--panel-2);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 10px 12px;
    font-size: 13px;
  }
  .ev.cmd { border-left: 3px solid var(--accent); }
  .ev.done { border-left: 3px solid var(--live); background: rgba(45, 212, 191, 0.06); }
  .ev.err { border-left: 3px solid var(--danger); background: var(--danger-soft); }
  .ev-meta {
    display: flex;
    justify-content: space-between;
    font: 500 11px/1 var(--mono);
    color: var(--muted);
    margin-bottom: 4px;
  }
  .ev-body { white-space: pre-wrap; word-break: break-word; }
  .confirm-box {
    margin: 0 16px 12px;
    padding: 14px;
    border-radius: 12px;
    border: 1px solid rgba(233, 161, 59, 0.55);
    background: rgba(233, 161, 59, 0.12);
    display: none;
    flex-direction: column;
    gap: 10px;
  }
  .confirm-box.show { display: flex; }
  .confirm-actions { display: flex; gap: 8px; }
  .screen-wrap {
    flex: 1;
    min-height: 220px;
    background: #07090d;
    display: flex;
    align-items: center;
    justify-content: center;
    position: relative;
    overflow: hidden;
  }
  #screen-img {
    max-width: 100%;
    max-height: 100%;
    object-fit: contain;
    display: none;
  }
  #screen-empty {
    color: var(--muted);
    font-size: 13px;
    text-align: center;
    padding: 20px;
  }
  .readiness-list {
    padding: 10px 14px;
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 8px;
    max-height: 190px;
    overflow-y: auto;
  }
  .piece {
    background: var(--panel-2);
    border: 1px solid var(--border);
    border-radius: 9px;
    padding: 8px 10px;
    font-size: 12px;
  }
  .piece-top {
    display: flex;
    align-items: center;
    gap: 6px;
    font-weight: 600;
  }
  .piece-ok { color: var(--live); }
  .piece-miss { color: var(--accent); }
  .piece-detail {
    color: var(--muted);
    font-size: 11px;
    margin-top: 2px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  dialog#settings-modal {
    background: var(--panel);
    color: var(--text);
    border: 1px solid var(--border);
    border-radius: 16px;
    padding: 20px;
    width: min(480px, 92vw);
    box-shadow: 0 24px 60px rgba(0, 0, 0, 0.65);
  }
  dialog::backdrop { background: rgba(0, 0, 0, 0.65); backdrop-filter: blur(4px); }
  .field { display: flex; flex-direction: column; gap: 6px; margin-bottom: 14px; }
  .field label { font-size: 12px; color: var(--muted); font-weight: 600; }
  .field input, .field select {
    background: var(--panel-2);
    color: var(--text);
    border: 1px solid var(--border);
    border-radius: 9px;
    padding: 10px 12px;
    font: 13.5px var(--sans);
  }
  .modal-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 8px; }
  .plan-steps {
    list-style: none;
    margin: 0;
    padding: 10px 16px 6px;
    border-bottom: 1px solid var(--border);
    display: none;
    flex-direction: column;
    gap: 6px;
  }
  .plan-steps.show { display: flex; }
  .plan-steps li {
    display: flex;
    align-items: center;
    gap: 10px;
    font-size: 12.5px;
    color: var(--muted);
  }
  .plan-steps li .pnum {
    width: 20px;
    height: 20px;
    border-radius: 50%;
    border: 1px solid var(--border);
    background: var(--panel-2);
    display: grid;
    place-items: center;
    font: 600 11px/1 var(--mono);
    flex: none;
  }
  .plan-steps li.active { color: var(--accent); font-weight: 600; }
  .plan-steps li.active .pnum { border-color: var(--accent); background: var(--accent-soft); color: var(--accent); }
  .plan-steps li.done { color: var(--live); }
  .plan-steps li.done .pnum { border-color: var(--live); background: var(--live-soft); color: var(--live); }
  #practice-stage {
    position: absolute;
    inset: 0;
    display: none;
    align-items: center;
    justify-content: center;
    gap: 14px;
    padding: 16px;
    background: radial-gradient(600px 320px at 50% 20%, rgba(45, 212, 191, 0.14), #090d14 75%);
  }
  #practice-stage.show { display: flex; }
  .sim-win {
    background: #141b27;
    border: 1px solid rgba(255, 255, 255, 0.12);
    border-radius: 12px;
    box-shadow: 0 18px 40px rgba(0, 0, 0, 0.55);
    overflow: hidden;
  }
  .sim-calc { width: 220px; }
  .sim-note { width: 240px; display: none; }
  .sim-note.show { display: block; }
  .sim-bar {
    display: flex;
    justify-content: space-between;
    padding: 8px 11px;
    font-size: 11.5px;
    font-weight: 600;
    background: rgba(255, 255, 255, 0.04);
    border-bottom: 1px solid var(--border);
  }
  .sim-disp {
    text-align: right;
    padding: 10px 12px 6px;
    font: 600 26px/1.1 var(--mono);
  }
  .sim-formula {
    text-align: right;
    padding: 4px 12px 0;
    font: 500 11px/1 var(--mono);
    color: var(--muted);
    min-height: 15px;
  }
  .sim-pad {
    display: grid;
    grid-template-columns: repeat(4, 1fr);
    gap: 4px;
    padding: 8px;
  }
  .sim-pad span {
    height: 30px;
    display: grid;
    place-items: center;
    border-radius: 6px;
    background: #1c2434;
    font: 600 13px/1 var(--sans);
    transition: all 0.12s ease;
  }
  .sim-pad span.op { background: #222d40; color: var(--accent); }
  .sim-pad span.eq { background: var(--live); color: #091116; }
  .sim-pad span.pressed { background: var(--accent); color: #111; transform: scale(0.94); }
  .sim-pad span.guide { outline: 2px solid var(--accent); background: var(--accent-soft); color: var(--accent); }
  .sim-paper {
    margin: 0;
    padding: 12px;
    min-height: 165px;
    max-height: 200px;
    overflow: auto;
    font: 12.5px/1.55 var(--mono);
    white-space: pre-wrap;
    color: #dbe6f5;
  }
</style>
</head>
<body>
<div class="app">
  <header>
    <div class="brand">
      <span class="brand-dot"></span>
      <span>Drishti Studio</span>
    </div>
    <span class="version" id="ver-badge"></span>
    <span class="version" id="run-state">Idle</span>
    <div class="spacer"></div>
    <button class="pill-btn" id="practice-btn" title="Try built-in Calculator & Notepad simulator with zero setup">Practice</button>
    <button class="pill-btn mode-btn dry" id="mode-toggle" title="Toggle between Safe Dry-Run and Live Desktop Control">
      <span class="dot-ind"></span>
      <span id="mode-label">Dry-Run</span>
    </button>
    <button class="pill-btn" id="provider-btn">
      <span id="provider-label">Loading model...</span>
    </button>
  </header>

  <main>
    <section class="col">
      <div class="card composer">
        <div class="input-row">
          <textarea id="prompt" placeholder="Tell Drishti what to do... (e.g. Calculate 48 * 7 and save the result in Notepad)"></textarea>
          <button class="btn btn-ghost" id="voice-btn" title="Listen via Microphone (Telugu / Hindi / English)">Mic</button>
          <button class="btn btn-ghost" id="preview-btn" title="Preview steps before running">Preview</button>
          <button class="btn btn-primary" id="run-btn">Run</button>
          <button class="btn btn-danger" id="stop-btn" style="display:none">Stop (Esc)</button>
        </div>
        <div class="chips">
          <select id="window-select" title="Target window (optional)" style="background:var(--panel-2);color:var(--text);border:1px solid var(--border);border-radius:999px;padding:4px 10px;font-size:12px">
            <option value="">All windows</option>
          </select>
          <button class="chip" data-text="Calculate 48 × 7 and save the result in Notepad." data-practice="1">Practice: 48 × 7 → Notepad</button>
          <button class="chip" data-text="Show me the multiply button in Calculator." data-practice="1">Practice: Guide me</button>
          <button class="chip" data-text="hi" data-provider="fake:demo">Try Demo (no key needed)</button>
          <button class="chip" data-text="Open Notepad and type hello from Drishti">Open Notepad &amp; type</button>
          <button class="chip" data-text="Open Chrome and go to example.com">Open Chrome</button>
        </div>
      </div>

      <div class="card feed-card">
        <div class="card-head">
          <span>Live Execution</span>
          <div style="display:flex;gap:6px">
            <button class="btn btn-ghost" id="notes-btn" title="View saved notes in ~/Drishti Notes">Notes</button>
            <button class="btn btn-ghost" id="journal-btn" title="View recent action journal">Journal</button>
            <button class="btn btn-ghost" id="undo-btn" title="Undo the last typed/acted line">Undo</button>
            <button class="btn btn-ghost" id="clear-btn">Clear</button>
          </div>
        </div>
        <div class="confirm-box" id="confirm-box">
          <div style="font-weight:600;color:var(--accent)">Confirmation Required</div>
          <div id="confirm-text" style="font-size:13px"></div>
          <div class="confirm-actions">
            <button class="btn btn-primary" id="confirm-yes" style="padding:8px 14px">Approve &amp; Run</button>
            <button class="btn btn-danger" id="confirm-no" style="padding:8px 14px">Reject</button>
          </div>
        </div>
        <ol class="plan-steps" id="plan-steps"></ol>
        <div id="feed">
          <div class="ev">
            <div class="ev-meta"><span>READY</span><span>Drishti Studio</span></div>
            <div class="ev-body">Type an instruction above and click Run. Click <b>Practice</b> to test Calculator &amp; Notepad offline with zero setup, or switch to <b>LIVE</b> to control your real desktop.</div>
          </div>
        </div>
      </div>
    </section>

    <section class="col">
      <div class="card" style="flex:1.2">
        <div class="card-head">
          <span id="screen-title">Live Screen View</span>
          <div style="display:flex;align-items:center;gap:8px">
            <select id="display-select" style="background:var(--panel-2);color:var(--text);border:1px solid var(--border);border-radius:7px;padding:3px 8px;font:500 11px var(--sans)"></select>
            <span id="screen-meta" style="font:500 11px var(--mono)">refreshing...</span>
          </div>
        </div>
        <div class="screen-wrap">
          <img id="screen-img" alt="Live Desktop Preview">
          <div id="screen-empty">No display available on this session (headless or capture unavailable).</div>
          <div id="practice-stage">
            <div class="sim-win sim-calc">
              <div class="sim-bar"><span>Calculator</span><span style="color:var(--muted)">Standard</span></div>
              <div class="sim-formula" id="sim-formula"></div>
              <div class="sim-disp" id="sim-disp">0</div>
              <div class="sim-pad" id="sim-pad"></div>
            </div>
            <div class="sim-win sim-note" id="sim-note">
              <div class="sim-bar"><span>Note · Notepad</span><span style="color:var(--live)">Saved</span></div>
              <pre class="sim-paper" id="sim-paper"></pre>
            </div>
          </div>
        </div>
      </div>

      <div class="card" id="controls-card" style="display:none">
        <div class="card-head">
          <span>Window Controls</span>
          <span id="controls-count" style="font:500 11px var(--mono)">0</span>
        </div>
        <div class="chips" id="controls-list" style="padding:10px 14px;max-height:110px;overflow-y:auto"></div>
      </div>

      <div class="card">
        <div class="card-head">
          <span>System Readiness</span>
          <button class="btn btn-ghost" id="refresh-status-btn">Refresh</button>
        </div>
        <div class="readiness-list" id="readiness-list"></div>
      </div>
    </section>
  </main>
</div>

<dialog id="settings-modal">
  <h3 style="margin:0 0 14px">Model &amp; Provider Setup</h3>
  <div class="field">
    <label>Provider &amp; Model Spec</label>
    <input id="cfg-provider" placeholder="e.g. openrouter:google/gemini-3.1-flash-lite or ollama:qwen2.5vl:7b">
  </div>
  <div class="field" id="ollama-wrap" style="display:none">
    <label>Detected Local Ollama Models</label>
    <div class="chips" id="ollama-list"></div>
  </div>
  <div class="field">
    <label>API Key (optional for Ollama / fake:demo)</label>
    <input id="cfg-apikey" type="password" placeholder="Paste OPENROUTER_API_KEY / OPENAI_API_KEY / etc.">
  </div>
  <div class="modal-actions">
    <button class="btn btn-ghost" id="cfg-cancel">Cancel</button>
    <button class="btn btn-primary" id="cfg-save" style="padding:9px 16px">Save</button>
  </div>
</dialog>

<script>
const $ = (s) => document.querySelector(s);
let state = { live: false, running: false, provider: "", confirmId: null };

function addEvent(kind, title, body) {
  const feed = $("#feed");
  const el = document.createElement("div");
  el.className = "ev " + kind;
  const now = new Date().toLocaleTimeString();
  el.innerHTML = `<div class="ev-meta"><span>${title}</span><span>${now}</span></div><div class="ev-body"></div>`;
  el.querySelector(".ev-body").textContent = body;
  feed.appendChild(el);
  feed.scrollTop = feed.scrollHeight;
}

function renderMode() {
  const btn = $("#mode-toggle");
  const lbl = $("#mode-label");
  btn.classList.toggle("live", state.live);
  btn.classList.toggle("dry", !state.live);
  lbl.textContent = state.live ? "LIVE (Desktop Control)" : "Dry-Run (Safe)";
}

function renderRunning() {
  $("#run-btn").disabled = state.running;
  $("#voice-btn").disabled = state.running;
  $("#stop-btn").style.display = state.running ? "inline-flex" : "none";
  $("#run-state").textContent = state.running ? "Running..." : "Idle";
}

async function loadStatus() {
  const res = await fetch("/api/status");
  const data = await res.json();
  state.live = !!data.live;
  state.running = !!data.running;
  state.provider = data.provider || "";
  $("#ver-badge").textContent = data.version ? "v" + data.version : "";
  $("#provider-label").textContent = state.provider + (data.has_key ? "" : " (no key)");
  $("#cfg-provider").value = state.provider;
  renderMode();
  renderRunning();

  const ollamaModels = data.ollama_models || [];
  $("#setup-banner").classList.toggle("show", !data.has_key && !ollamaModels.length);

  const dispSel = $("#display-select");
  dispSel.innerHTML = "";
  for (const d of data.displays || []) {
    const opt = document.createElement("option");
    opt.value = String(d.id);
    opt.textContent = d.label;
    if (d.id === data.display_id) opt.selected = true;
    dispSel.appendChild(opt);
  }

  const ollamaList = $("#ollama-list");
  ollamaList.innerHTML = "";
  $("#ollama-wrap").style.display = ollamaModels.length ? "flex" : "none";
  for (const m of ollamaModels) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "chip";
    b.textContent = m;
    b.onclick = () => { $("#cfg-provider").value = m; };
    ollamaList.appendChild(b);
  }

  const list = $("#readiness-list");
  list.innerHTML = "";
  for (const p of data.pieces || []) {
    const div = document.createElement("div");
    div.className = "piece";
    div.innerHTML = `<div class="piece-top"><span class="${p.ok ? "piece-ok" : "piece-miss"}">${p.ok ? "OK" : "MISS"}</span><span></span></div><div class="piece-detail"></div>`;
    div.querySelector(".piece-top span:last-child").textContent = p.name;
    div.querySelector(".piece-detail").textContent = p.detail || "";
    list.appendChild(div);
  }
}

$("#display-select").onchange = async (e) => {
  await fetch("/api/config", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ display_id: Number(e.target.value) }),
  });
  refreshScreen();
};
$("#banner-model-btn").onclick = () => $("#settings-modal").showModal();
$("#banner-demo-btn").onclick = () => {
  $("#prompt").value = "hi";
  startRun("fake:demo");
};
$("#banner-live-btn").onclick = () => {
  state.live = true;
  renderMode();
};

async function refreshScreen() {
  try {
    const res = await fetch("/api/screen.jpg?t=" + Date.now());
    if (res.status === 200) {
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const img = $("#screen-img");
      if (img.dataset.url) URL.revokeObjectURL(img.dataset.url);
      img.dataset.url = url;
      img.src = url;
      img.style.display = "block";
      $("#screen-empty").style.display = "none";
      $("#screen-meta").textContent = Math.round(blob.size / 1024) + " KB · live";
    } else {
      $("#screen-img").style.display = "none";
      $("#screen-empty").style.display = "block";
      $("#screen-meta").textContent = "no display";
    }
  } catch {
    $("#screen-meta").textContent = "offline";
  }
}

async function startRun(overrideProvider = null, useVoice = false) {
  const text = $("#prompt").value.trim();
  if ((!useVoice && !text) || state.running) return;
  state.running = true;
  renderRunning();
  addEvent("cmd", useVoice ? "VOICE" : "TASK", useVoice ? "Listening on microphone..." : text);
  const res = await fetch("/api/run", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      text,
      voice: useVoice,
      live: state.live,
      provider: overrideProvider || state.provider,
    }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ error: "Failed to start" }));
    addEvent("err", "ERROR", err.error || "Failed to start");
    state.running = false;
    renderRunning();
  }
}

let practiceMode = false;
let practiceAborted = false;
const SIM_KEYS = ["C","÷","×","⌫","7","8","9","−","4","5","6","+","1","2","3","="];
const simPad = $("#sim-pad");
SIM_KEYS.forEach((k) => {
  const s = document.createElement("span");
  s.textContent = k;
  s.dataset.key = k;
  if (["÷","×","−","+","C","⌫"].includes(k)) s.className = "op";
  if (k === "=") s.className = "eq";
  simPad.appendChild(s);
});

function setPracticeMode(on) {
  practiceMode = !!on;
  $("#practice-btn").classList.toggle("live", practiceMode);
  $("#practice-stage").classList.toggle("show", practiceMode);
  $("#screen-title").textContent = practiceMode ? "Practice Desktop (Simulated)" : "Live Screen View";
  $("#display-select").style.display = practiceMode ? "none" : "inline-block";
  if (practiceMode) $("#screen-meta").textContent = "zero setup · safe";
}

function setPlanSteps(items, activeIdx = -1) {
  const ol = $("#plan-steps");
  ol.innerHTML = "";
  ol.classList.toggle("show", items.length > 0);
  items.forEach((txt, i) => {
    const li = document.createElement("li");
    if (i < activeIdx) li.className = "done";
    else if (i === activeIdx) li.className = "active";
    li.innerHTML = `<span class="pnum">${i < activeIdx ? "✓" : i + 1}</span><span></span>`;
    li.querySelector("span:last-child").textContent = txt;
    ol.appendChild(li);
  });
}

async function runPracticeTask(text) {
  setPracticeMode(true);
  practiceAborted = false;
  state.running = true;
  renderRunning();
  simPad.querySelectorAll("span").forEach((el) => el.classList.remove("pressed", "guide"));
  $("#sim-note").classList.remove("show");
  $("#sim-formula").textContent = "";
  $("#sim-disp").textContent = "0";
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const clean = text.trim();
  const guide = /(?:show|where is|highlight|find).*(plus|minus|multiply|divide|equals|clear)/i.exec(clean);
  const calc = /([0-9]{1,4})\\s*(multiplied by|divided by|plus|minus|times|[+*x/×÷−-])\\s*([0-9]{1,4})(.*(?:note|notepad|save|write))?/i.exec(clean);
  const note = /^(?:note\\s*:\\s*|write\\s+in\\s+notepad\\s*[:,-]?\\s*)(.+)$/i.exec(clean);
  try {
    if (guide) {
      const map = { plus:"+", minus:"−", multiply:"×", divide:"÷", equals:"=", clear:"C" };
      const sym = map[guide[1].toLowerCase()] || "×";
      const steps = ["Open Calculator", `Highlight "${guide[1]}" (${sym}) button`];
      setPlanSteps(steps, 0);
      await wait(350);
      if (practiceAborted) throw new Error("Stopped by user (Esc)");
      setPlanSteps(steps, 1);
      const btn = [...simPad.children].find((el) => el.dataset.key === sym);
      if (btn) btn.classList.add("guide");
      await wait(450);
      setPlanSteps(steps, 2);
      addEvent("done", "PRACTICE", `Highlighted ${guide[1]} (${sym}) in Calculator.`);
    } else if (calc) {
      const a = Number(calc[1]), b = Number(calc[3]);
      const opRaw = calc[2].toLowerCase();
      const opMap = { plus:"+", "+":"+", minus:"−", "-":"−", "−":"−", times:"×", x:"×", "*":"×", "×":"×", "multiplied by":"×", "/":"÷", "÷":"÷", "divided by":"÷" };
      const op = opMap[opRaw] || "×";
      const res = op === "+" ? a + b : op === "−" ? a - b : op === "×" ? a * b : Math.floor(a / b);
      const saveNote = !!calc[4];
      const steps = [`Enter ${a} ${op} ${b} in Calculator`, `Verify result (${res})`, ...(saveNote ? ["Save result in Notepad"] : [])];
      setPlanSteps(steps, 0);
      $("#sim-formula").textContent = `${a} ${op} ${b}`;
      for (const ch of String(a) + op + String(b) + "=") {
        if (practiceAborted) throw new Error("Stopped by user (Esc)");
        const btn = [...simPad.children].find((el) => el.dataset.key === ch);
        if (btn) { btn.classList.add("pressed"); await wait(160); btn.classList.remove("pressed"); }
        else await wait(110);
      }
      $("#sim-disp").textContent = String(res);
      setPlanSteps(steps, 1);
      await wait(350);
      if (practiceAborted) throw new Error("Stopped by user (Esc)");
      if (saveNote) {
        setPlanSteps(steps, 2);
        $("#sim-note").classList.add("show");
        $("#sim-paper").textContent = `${a} ${op} ${b} = ${res}`;
        await wait(350);
      }
      setPlanSteps(steps, steps.length);
      addEvent("done", "PRACTICE", `Verified ${a} ${op} ${b} = ${res}` + (saveNote ? " and saved to Notepad." : "."));
    } else if (note) {
      const steps = ["Open Notepad", "Write note text"];
      setPlanSteps(steps, 0);
      await wait(300);
      setPlanSteps(steps, 1);
      $("#sim-note").classList.add("show");
      $("#sim-paper").textContent = note[1].trim();
      await wait(300);
      setPlanSteps(steps, 2);
      addEvent("done", "PRACTICE", "Saved note in simulated Notepad.");
    } else {
      addEvent("err", "PRACTICE", "Try 'Calculate 48 × 7 and save the result in Notepad.' or 'Show me the multiply button in Calculator.'");
    }
  } catch (err) {
    addEvent("err", "STOPPED", err.message || "Stopped.");
  } finally {
    state.running = false;
    renderRunning();
  }
}

async function loadWindows() {
  try {
    const res = await fetch("/api/windows");
    const data = await res.json();
    const sel = $("#window-select");
    const cur = sel.value;
    sel.innerHTML = '<option value="">All windows</option>';
    for (const w of data.windows || []) {
      const opt = document.createElement("option");
      opt.value = w;
      opt.textContent = w;
      if (w === cur) opt.selected = true;
      sel.appendChild(opt);
    }
  } catch {}
}
loadWindows();

async function loadControls(win) {
  const card = $("#controls-card");
  const list = $("#controls-list");
  list.innerHTML = "";
  if (!win) { card.style.display = "none"; return; }
  try {
    const res = await fetch("/api/elements?window=" + encodeURIComponent(win));
    const data = await res.json();
    const ctrls = data.controls || [];
    $("#controls-count").textContent = String(ctrls.length);
    card.style.display = "flex";
    for (const c of ctrls.slice(0, 30)) {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "chip";
      b.textContent = c.name + (c.role ? ` (${c.role})` : "");
      b.onclick = () => { $("#prompt").value = `Show me ${c.name} in ${win}`; };
      list.appendChild(b);
    }
  } catch { card.style.display = "none"; }
}

$("#window-select").onchange = async (e) => {
  const win = e.target.value || "";
  await fetch("/api/config", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ window: win }),
  });
  refreshScreen();
  loadControls(win);
};

$("#preview-btn").onclick = async () => {
  const txt = $("#prompt").value.trim();
  if (!txt) return;
  const win = $("#window-select").value || "";
  const res = await fetch("/api/preview", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text: txt, window: win }),
  });
  const data = await res.json().catch(() => ({}));
  setPlanSteps(data.steps || [], 0);
  if (data.blocked_reason) {
    addEvent("err", "AUTHORITY GUARD", data.blocked_reason);
  } else {
    addEvent("cmd", "PREVIEW", (data.builtin ? "Built-in zero-key plan ready." : "Model plan preview ready.") + " Click Run to execute.");
  }
};

$("#practice-btn").onclick = () => setPracticeMode(!practiceMode);
$("#run-btn").onclick = () => {
  const txt = $("#prompt").value.trim();
  if (practiceMode) runPracticeTask(txt);
  else startRun();
};
$("#voice-btn").onclick = async () => {
  const btn = $("#voice-btn");
  btn.disabled = true;
  btn.textContent = "Listening...";
  addEvent("cmd", "VOICE", "Listening for one utterance (review transcript before running)...");
  try {
    const res = await fetch("/api/transcribe", { method: "POST" });
    const data = await res.json().catch(() => ({ ok: false, error: "Transcription failed." }));
    if (data.ok && data.text) {
      $("#prompt").value = data.text;
      addEvent("done", "TRANSCRIPT", `Heard: "${data.text}" — edit if needed, then click Preview or Run.`);
    } else {
      addEvent("err", "VOICE", data.error || "Could not transcribe.");
    }
  } finally {
    btn.disabled = false;
    btn.textContent = "Mic";
  }
};
$("#undo-btn").onclick = async () => {
  const res = await fetch("/api/undo", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ dry_run: !state.live }),
  });
  const data = await res.json().catch(() => ({ output: "Undo failed" }));
  addEvent(data.ok ? "done" : "err", "UNDO", data.output || "");
};
$("#prompt").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    $("#run-btn").click();
  }
});
async function doStop() {
  if (practiceMode) { practiceAborted = true; return; }
  await fetch("/api/stop", { method: "POST" });
  addEvent("err", "STOPPED", "Stop requested by user.");
}
$("#stop-btn").onclick = doStop;
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && state.running) doStop();
});
$("#mode-toggle").onclick = () => {
  setPracticeMode(false);
  state.live = !state.live;
  renderMode();
};
$("#clear-btn").onclick = () => { $("#feed").innerHTML = ""; setPlanSteps([]); };
$("#notes-btn").onclick = async () => {
  const res = await fetch("/api/notes");
  const data = await res.json().catch(() => ({ notes: [] }));
  const notes = data.notes || [];
  if (!notes.length) {
    addEvent("", "NOTES", "No saved notes in ~/Drishti Notes yet.");
    return;
  }
  for (const n of notes.slice(0, 10)) {
    addEvent("done", "NOTE · " + n.name, n.text);
  }
};
$("#journal-btn").onclick = async () => {
  const res = await fetch("/api/journal");
  const data = await res.json().catch(() => ({ entries: [] }));
  const entries = data.entries || [];
  if (!entries.length) {
    addEvent("", "JOURNAL", "No recorded actions in journal yet.");
    return;
  }
  for (const e of entries.slice(0, 10)) {
    const label = [e.verb || e.kind || "entry", e.target || e.text || e.line || ""].filter(Boolean).join(" · ");
    addEvent("", "JOURNAL", label || JSON.stringify(e));
  }
};
$("#refresh-status-btn").onclick = loadStatus;
$("#provider-btn").onclick = () => $("#settings-modal").showModal();
$("#cfg-cancel").onclick = () => $("#settings-modal").close();
$("#cfg-save").onclick = async () => {
  const provider = $("#cfg-provider").value.trim();
  const apiKey = $("#cfg-apikey").value.trim();
  await fetch("/api/config", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ provider, api_key: apiKey }),
  });
  $("#cfg-apikey").value = "";
  $("#settings-modal").close();
  await loadStatus();
};
document.querySelectorAll(".chip").forEach((c) => {
  c.onclick = () => {
    const txt = c.dataset.text || "";
    $("#prompt").value = txt;
    if (c.dataset.practice) runPracticeTask(txt);
    else { setPracticeMode(false); startRun(c.dataset.provider || null); }
  };
});
$("#confirm-yes").onclick = async () => {
  if (!state.confirmId) return;
  await fetch("/api/confirm", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ id: state.confirmId, approved: true }),
  });
  $("#confirm-box").classList.remove("show");
  state.confirmId = null;
};
$("#confirm-no").onclick = async () => {
  if (!state.confirmId) return;
  await fetch("/api/confirm", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ id: state.confirmId, approved: false }),
  });
  $("#confirm-box").classList.remove("show");
  state.confirmId = null;
};

const es = new EventSource("/api/events");
es.onmessage = (msg) => {
  const ev = JSON.parse(msg.data);
  if (ev.kind === "log") {
    addEvent("", "LOG", ev.text);
  } else if (ev.kind === "confirm") {
    state.confirmId = ev.id;
    $("#confirm-text").textContent = ev.text;
    $("#confirm-box").classList.add("show");
  } else if (ev.kind === "done") {
    state.running = false;
    renderRunning();
    $("#confirm-box").classList.remove("show");
    addEvent(ev.code === 0 ? "done" : "err", ev.code === 0 ? "FINISHED" : "EXITED " + ev.code, ev.text || "Done.");
    refreshScreen();
  }
};

loadStatus();
refreshScreen();
setInterval(() => { if (!practiceMode) refreshScreen(); }, 2500);
</script>
</body>
</html>
"""
