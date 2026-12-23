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
          <textarea id="prompt" placeholder="Tell Drishti what to do... (e.g. Open Notepad and type release notes)"></textarea>
          <button class="btn btn-ghost" id="voice-btn" title="Listen via Microphone (Telugu / Hindi / English)">Mic</button>
          <button class="btn btn-primary" id="run-btn">Run</button>
          <button class="btn btn-danger" id="stop-btn" style="display:none">Stop</button>
        </div>
        <div class="chips">
          <button class="chip" data-text="hi" data-provider="fake:demo">Try Demo (no key needed)</button>
          <button class="chip" data-text="Open Notepad and type hello from Drishti">Open Notepad &amp; type</button>
          <button class="chip" data-text="What is currently open on my screen?">Describe screen</button>
          <button class="chip" data-text="Open Chrome and go to example.com">Open Chrome</button>
        </div>
      </div>

      <div class="card feed-card">
        <div class="card-head">
          <span>Live Execution</span>
          <div style="display:flex;gap:6px">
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
        <div id="feed">
          <div class="ev">
            <div class="ev-meta"><span>READY</span><span>Drishti Studio</span></div>
            <div class="ev-body">Type an instruction above and click Run. Switch to <b>LIVE</b> in the top bar when you want Drishti to actually click and type on your desktop.</div>
          </div>
        </div>
      </div>
    </section>

    <section class="col">
      <div class="card" style="flex:1.2">
        <div class="card-head">
          <span>Live Screen View</span>
          <span id="screen-meta" style="font:500 11px var(--mono)">refreshing...</span>
        </div>
        <div class="screen-wrap">
          <img id="screen-img" alt="Live Desktop Preview">
          <div id="screen-empty">No display available on this session (headless or capture unavailable).</div>
        </div>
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

$("#run-btn").onclick = () => startRun();
$("#voice-btn").onclick = () => startRun(null, true);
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
    startRun();
  }
});
$("#stop-btn").onclick = async () => {
  await fetch("/api/stop", { method: "POST" });
  addEvent("err", "STOPPED", "Stop requested by user.");
};
$("#mode-toggle").onclick = () => {
  state.live = !state.live;
  renderMode();
};
$("#clear-btn").onclick = () => { $("#feed").innerHTML = ""; };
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
    $("#prompt").value = c.dataset.text || "";
    startRun(c.dataset.provider || null);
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
setInterval(refreshScreen, 2500);
</script>
</body>
</html>
"""
