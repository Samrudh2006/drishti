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

from .. import brand

PAGE = """<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="theme-color" content="#0e1116">
<title>Drishti: first run</title>
<style>
  :root { __TOKENS__ }
  * { box-sizing: border-box; -webkit-tap-highlight-color: transparent; }
  html, body { margin:0; background:var(--ink); color:var(--text);
    font: 16px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
  /* His type, not the browser's default UI sans: a classic serif for the words, and the
     monospace for keys and commands where a fixed width is the point. */
  body { position:relative; min-height:100vh; box-sizing:border-box; padding: 40px 20px 56px; max-width: 780px; margin: 0 auto;
    font-family: Georgia, "Iowan Old Style", "Palatino Linotype", "Book Antiqua", serif; }
  h1, h2 { font-family: Georgia, "Iowan Old Style", "Palatino Linotype", "Book Antiqua", serif;
    letter-spacing:.01em; }
  kbd, code, pre { font-family: "Cascadia Mono", "SFMono-Regular", Consolas, monospace; }
  header { display:flex; align-items:center; gap:12px; margin-bottom: 26px; }
  /* His mark, downscaled and nothing else: no redraw, no simplification. */
  img.eye { width:40px; height:40px; border-radius:9px; flex:0 0 auto; object-fit:contain; }
  /* One mark, the one that applies now, drawn large. The seven were shown together here
     and two of his marks - Ready and Heard you - are the same mark at a usable size, so a
     legend was the only place in the product where his own art looked unclear. In use he
     meets one mark at a time, on the pill, at the moment it means something; onboarding
     does not need to invent the situation that made them ambiguous. */
  /* The ground. His ink, his marigold, his mark - nothing generated and nothing new.
     The glow is 22% at its brightest and gone by 520px, which is enough to see on a
     capture and still leaves every label at its own contrast. The mark sits WHOLE
     inside the window at 12% with a normal blend: screen blending dissolved the dark
     half of his drawing into the ink and left a stain, and a mark clipped by the corner
     loses the shape that makes it readable in the first place. */
  body.wall::before { content:""; position:fixed; inset:0; z-index:-1; pointer-events:none;
    background:radial-gradient(1100px 520px at 50% -120px, rgba(233,161,59,0.22), rgba(233,161,59,0) 74%); }
  /* Centred in the band under the card, where the screens end in empty space: the whole
     eye is inside the window and nothing is on top of it, so the lid, the iris and the
     marigold along the lower lid all survive at 13%. */
  .watermark { position:absolute; left:50%; margin-left:-230px; bottom:10px; width:460px; height:230px;
    z-index:0; opacity:0.17; pointer-events:none; display:none; }
  body.wall .watermark { display:block; }
  /* The wallpaper is at the bottom of the stack and the page sits on top of it. Without
     this the ink painted on the body covers both, and all that shows is the strip below
     the body's own box - which is what the first attempt looked like. */
  /* The watermark is positioned against the page, not the window: on Welcome that is the
     band under the card, and on Ready it is under the last card, so it never sits behind
     a paragraph. The ink is painted on the body, so the mark needs to be inside that
     painting context - hence a positive index on the mark and on the content above it. */
  body.wall .watermark { z-index:0; }
  body.wall > *:not(.watermark) { position:relative; z-index:1; }
  .watermark img { width:100%; height:100%; object-fit:contain; }
  .pillpreview { display:inline-flex; align-items:center; gap:12px; padding:7px 18px 7px 8px;
    border-radius:999px; background:rgba(251,241,222,0.07); border:1px solid var(--line);
    margin:0 0 16px; box-shadow:0 6px 18px rgba(0,0,0,0.35); }
  .pillpreview img { width:96px; height:48px; display:block; }
  .pillpreview span { font-size:13.5px; color:var(--dim); }
  .pillpreview b { color:var(--text); font-weight:normal; }
  .statehero { display:flex; align-items:center; gap:14px; margin:14px 0 2px; }
  .statehero img { width:84px; height:84px; display:block; }
  .statehero .word { font-size:13px; letter-spacing:.14em; color:var(--text); }
  .statehero .line { font-size:12.5px; color:var(--dim); margin-top:3px; max-width:430px; }
  .stateshead { margin:18px 0 0; font-size:13.5px; color:var(--text); }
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
  #vbar { height:8px; background:#202834; border-radius:999px; overflow:hidden; margin:10px 0 6px; }
  #fill, #vfill { height:100%; width:0%; background:var(--accent); transition:width .4s ease; }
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

  /* The first run is a short walk, not a wall of cards. Five steps, one on screen at a
     time, and every one of them can be left: a person who does not want to set up voice
     still gets to a task. */
  nav.rail { display:flex; gap:6px; margin:14px 0 10px; flex-wrap:wrap; }
  nav.rail .step { flex:1 1 0; min-width:0; display:flex; align-items:center; gap:7px;
    background:transparent; border:1px solid var(--line); border-radius:10px;
    color:var(--dim); padding:7px 9px; font:inherit; font-size:12.5px; cursor:pointer;
    text-align:left; }
  nav.rail .step .n { display:inline-flex; align-items:center; justify-content:center;
    width:19px; height:19px; border-radius:50%; border:1px solid currentColor;
    font-size:11.5px; flex:0 0 auto; }
  nav.rail .step.on { color:var(--text); border-color:var(--accent); background:var(--accent-wash); }
  nav.rail .step.done { color:var(--text); }
  nav.rail .step.done .n { background:var(--accent); color:#1a1410; border-color:var(--accent); }
  .wizard { display:flex; gap:8px; align-items:center; margin:14px 0 4px; }
  .meter { height:8px; border-radius:5px; background:var(--accent-wash); overflow:hidden; margin:10px 0 6px; }
  .meter > i { display:block; height:100%; width:0%; background:var(--accent); transition:width .08s linear; }
  select.dev { width:100%; padding:8px 9px; border-radius:9px; border:1px solid var(--line);
    background:var(--panel2, #201a16); color:var(--ink); font:inherit; }
  ul.never { list-style:none; padding:0; margin:10px 0 0; }
  ul.never li { padding:6px 0 6px 22px; position:relative; color:var(--text); font-size:13.5px; }
  ul.never li:before { content:"✓"; position:absolute; left:0; color:var(--accent); }
</style>

<div class="watermark"><img id="wallmark" alt=""></div>

<header>
  <img class="eye" data-asset="drishti-tile.png" alt="Drishti">
  <h1>Drishti</h1>
  <div id="chip">first run</div>
  <button class="ghost small" id="quit">Quit Drishti</button>
  <button class="ghost small close" id="panelclose" title="Close (Esc)" aria-label="Close">&#215;</button>
</header>

<!-- First when it is needed: the brain makes no picture of the screen until this is
     answered, so the question sits above everything else and does not go away by
     closing the page. -->
<nav class="rail" id="rail" aria-label="First run steps">
  <button class="step on" data-step="0"><span class="n">1</span><span>Welcome</span></button>
  <button class="step" data-step="1"><span class="n">2</span><span>Microphone</span></button>
  <button class="step" data-step="2"><span class="n">3</span><span>Try it</span></button>
  <button class="step" data-step="3"><span class="n">4</span><span>The gate</span></button>
  <button class="step" data-step="4"><span class="n">5</span><span>Its brain</span></button>
  <button class="step" data-step="5"><span class="n">6</span><span>Ready</span></button>
</nav>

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

<!-- Outside the steps on purpose: a brain that did not start is true of every step, and a
     card that only appears on the fifth one is a card the person never reaches. -->
<div class="card hidden" id="card-brain">
  <h2>Drishti's brain is not running</h2>
  <p id="brainsentence">Drishti's brain did not start, so nothing can run yet.</p>
  <p class="sub" id="braindetails"></p>
  <div class="row"><button class="small" id="braintry">Try again</button></div>
</div>

<div class="card" id="card-welcome">
  <div class="pillpreview"><img id="pillidle" alt="Drishti at rest"><span>Ask Drishti&hellip;
     <b>&ldquo;open Notepad and type hello&rdquo;</b></span></div>
  <h2>Say what you want done.</h2>
  <p class="sub">Drishti looks at your screen, then does it. Nothing is sent anywhere: the screen,
     your voice and the model all stay on this machine.</p>
  <ul class="never">
    <li>A destructive action always asks you first, every time.</li>
    <li>Hold <b>Ctrl + Alt + Space</b> to talk, or type below.</li>
    <li>Every step here can be skipped, and each one says what skipping costs.</li>
  </ul>
  <div class="row" style="margin-top:14px">
    <button id="welcomego">Set it up</button>
    <button class="ghost small" id="welcomeskip">Skip to the page</button>
  </div>
</div>

<div class="card hidden" id="card-mic">
  <h2>Can it hear you?</h2>
  <p class="sub" id="micwhy">Looking for a microphone&hellip;</p>
  <div id="micpick" class="hidden">
    <select class="dev" id="micdev" aria-label="Microphone"></select>
  </div>
  <div class="meter" id="micmeter"><i id="micfill"></i></div>
  <div class="row">
    <button id="michear">Say something, then check</button>
    <span class="muted" style="align-self:center" id="micnote" role="status"></span>
  </div>
  <p class="note">Voice needs a microphone; typing does not. Without a working microphone you can
     still do everything here by typing.</p>
</div>

<div class="card hidden" id="card-gate">
  <h2>It asks before it breaks something</h2>
  <p class="sub">Deleting, sending, buying, closing without saving: anything that cannot be undone stops
     and asks you, every time. A plain click on a menu, a scroll or a typed word does not ask.</p>
  <ul class="never">
    <li>The question names the action and the thing it would act on.</li>
    <li>No answer is not a yes. It waits, and then it does nothing.</li>
    <li>This is a promise the code keeps, not a setting you have to find.</li>
  </ul>
  <p class="note" id="gateproof">Checking that the gate is in this build&hellip;</p>
</div>

<div class="card hidden" id="card-ready">
  <h2>Ready, and private</h2>
  <p class="sub">Your screen and your voice stay on this PC. What leaves it is only what you would
     have typed: the request, and the picture of the screen the model needs to plan.</p>
  <div id="readyrows"></div>
  <ul class="never" id="readynumbers"></ul>
  <p class="sub" id="readysteps">Checking what this machine can do&hellip;</p>
  <p class="sub" id="downloadline" role="status"></p>
  <div class="statehero">
    <img data-asset="state-hold.png" alt="Ready">
    <div>
      <div class="word">READY</div>
      <div class="line">The mark changes as it works: Listening, Working, Heard you, Your turn,
         Stopped, and Error when something goes wrong.</div>
    </div>
  </div>
  <div class="wizard">
    <button class="ghost small" id="finish">Done for now</button>
  </div>
</div>

<div class="card" id="firstaction">
  <h2>One real request</h2>
  <p class="lead">Type what you want done on this machine and watch it happen. This is not a preview:
     it reads the screen, plans, and does what it can.</p>
  <p class="sub" id="firstnext" role="status">Checking which models are ready&hellip;</p>
  <p class="muted hidden" id="firstreconnect"></p>
  <button class="ghost small hidden" id="retry">Retry</button>
  <button class="small hidden" id="practice">Try it now</button>
  <p class="muted" style="margin:10px 0 0" id="practicenote"></p>
</div>

<div class="card hidden" id="card-hotkey">
  <h2 id="hotkeyhead">Hold these three keys</h2>
  <div class="keys" id="keys"><kbd>Ctrl</kbd><span class="plus">+</span><kbd>Alt</kbd><span class="plus">+</span><kbd>Space</kbd></div>
  <p class="sub">How you call it:</p>
  <div class="row" id="hotkeyrow">
    <select id="hotkeychoice" aria-label="How to call Drishti">
      <option value="ctrl+alt+space">Ctrl + Alt + Space: hold the three keys while you talk</option>
      <option value="double-ctrl">Double-tap Ctrl: tap it twice to start, twice again to send</option>
    </select>
    <button class="small" id="usehotkey">Use this</button>
  </div>
  <span class="note" id="hotkeynote" role="status"></span>
  <p class="sub" id="hotkeyvoice"></p>
  <p class="example">Say <b>&ldquo;open Notepad and type the shopping list&rdquo;</b>. It looks at the screen, then does it.
     Hold the keys again while it works to stop it.</p>
  <p id="herostatus">checking what this run can do&hellip;</p>
  <ul class="check" id="checklist"></ul>
  <div id="machine"></div>
</div>

<div class="card hidden" id="card-model">
  <h2>What it thinks with</h2>
  <p class="sub">Set up a model to run desktop tasks.</p>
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
    <button class="ghost small" id="recheck">Check again</button>
    <div id="saved" class="hidden" role="status"></div>
  </div>

  <div id="ways">
    <div>
      <p><b>Run a model on this PC</b></p>
        <span id="localhave" class="hidden">It is already running here. Press <b>Use this model</b> above,
          then close Drishti and open it again.</span>
        <span id="localinstall">
          <span id="localwhat">Checking for Ollama&hellip;</span>
          <span class="row" style="margin:8px 0 0">
            <button class="small" id="download">Download the model</button>
            <a id="getollama" class="hidden" href="https://ollama.com/download" target="_blank" rel="noreferrer">Install Ollama</a>
            <button class="ghost small" id="check">Check again</button>
            <span class="note" id="checknote" role="status"></span>
          </span>
          <div id="progress" class="hidden"><div id="bar"><div id="fill"></div></div><span id="pct"></span></div>
      <span class="note" id="pullicontinue">The download keeps going while you finish these steps.</span>
          <span class="note" id="localnote"></span>
          <span class="note" id="localupgrade"></span>
        </span>
    </div>
    <details>
      <summary>Use an OpenRouter key instead</summary>
      <p class="sub">This option sends task data to OpenRouter. Check your model’s price there before using it.</p>
      <p class="sub">Create a key at <a href="https://openrouter.ai/keys" target="_blank" rel="noreferrer">openrouter.ai/keys</a>, then paste it here:</p>
      <div class="row"><input id="key" type="password" placeholder="sk-or-..." autocomplete="off" spellcheck="false" aria-label="OpenRouter key">
      <button class="small" id="usekey">Use this key</button></div>
      <span class="note" id="keynote" role="status">Saved in your Windows user environment.</span>
    </details>
  </div>
  <div id="voiceways">
    <p><b>Understand speech on this PC</b></p>
  <p class="sub" id="voiceroute">Checking voice setup&hellip;</p>
    <p class="sub" id="voicespeak"></p>
    <div class="row hidden" id="voiceinstall">
      <button class="small" id="voicefetch">Download the speech model</button>
      <span class="note" id="voicenote" role="status"></span>
    </div>
    <div id="voiceprogress" class="hidden"><div id="vbar"><div id="vfill"></div></div><span id="vpct"></span></div>
    <details id="voicecmd">
      <summary>The command, if you prefer a terminal</summary>
      <div class="row"><code id="voicecommand"></code>
      <button class="ghost small" data-copy="voicecommand">Copy command</button></div>
    </details>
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
  <textarea id="ask" aria-label="Task to run" placeholder="Open Notepad and type hello"></textarea>
  <div class="row" style="margin-top:10px">
    <button id="run">Run it</button>
    <span class="muted" style="align-self:center" id="runwhy"></span>
  </div>
  <div id="note" role="status"></div>
  <div id="said"></div>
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

<details class="card" id="practicecard">
  <summary>About practice and scripted preview</summary>
  <p class="sub">Practice presses a control inside Drishti's practice window. It doesn't use a model or touch other apps.</p>
  <p class="sub">The scripted preview shows a fixed sequence. It doesn't use a real model or click anything.</p>
  <div class="row"><button class="ghost small" id="demo">Enable scripted preview</button></div>
  <p class="note" id="demonote" role="status"></p>
</details>

<div class="wizard">
  <button class="ghost small hidden" id="backbtn">Back</button>
  <button id="nextbtn">Next</button>
</div>

<footer>
  <span class="grow" id="closetext" role="status">Setup runs on this PC.</span>
  <button class="ghost small" id="done">Close for now</button>
</footer>

<script>
const BASE = location.pathname.replace(/\\/+$/, "");
// The page is served under a token (/s/<token>), so a relative image path drops the
// token and the mark comes back as a broken image. Every asset is addressed from BASE.
function loadAssets() {
  document.querySelectorAll("img[data-asset]").forEach((img) => {
    img.src = BASE + "/assets/" + img.dataset.asset;
  });
  const pill = document.getElementById("pillidle");
  if (pill) pill.src = BASE + "/pill/idle";
  // The watermark is the same drawing as the preview: the pill's own renderer at rest,
  // which keeps the cream sclera and the marigold lid that a flattened state plate loses.
  const wall = document.getElementById("wallmark");
  if (wall) wall.src = BASE + "/pill/idle";
}
loadAssets();
const $ = (id) => document.getElementById(id);
let state = null;
let detail = null;
let sending = false;
let pollGeneration = 0;
let actionsPending = 0;
let pollPending = false;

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
  $("practice").classList.toggle("hidden", !p.available);
  if (!p.available) return;
  $("practice").textContent = p.done ? "Try it again" : "Try it now";
  if (p.done && p.seconds_install_to_first_task !== null && p.seconds_install_to_first_task !== undefined) {
    text("practicenote", "Practice ran for " + p.seconds_install_to_first_task + " s (includes time since install).");
  } else if (p.done) {
    text("practicenote", "Practice complete. It did not run a desktop task.");
  } else {
    text("practicenote", "Three keys, one sentence, and it presses what you named. Nothing to install: it stays inside this window.");
  }
}

function renderModel(m) {
  $("modeldot").className = "dot" + (m.ready ? " ok" : "");
  text("modellabel", m.label);
  text("modeldetail", m.label === "the model check failed" ? "Open Ollama, then press Check again." : m.detail);
  $("ways").classList.toggle("hidden", m.ready && m.kind !== "demo");
  const offer = m.offer && m.kind !== "local";
  $("offer").classList.toggle("hidden", !offer);
  $("localhave").classList.toggle("hidden", !offer);
  $("localinstall").classList.toggle("hidden", !!offer);
  if (offer) $("uselocal").dataset.spec = m.offer;
  $("run").disabled = !m.ready || sending;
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

// The walk. One step on screen at a time, and each step names the cards it owns - so a
// card that already existed (the first task, the model) is a step rather than a second
// copy of one. Nothing here decides anything: the readings still do, and a step is only
// how a person finds them in the order the first run needs them.
const STEP_CARDS = [
  ["card-welcome"],
  ["card-mic"],
  ["firstaction", "card-task"],
  ["card-gate"],
  ["card-model"],
  ["card-ready", "rows", "card-hotkey"]
];
let step = 0;
// A brain that did not start is not a screen that "ends in empty space": the wallpaper is
// sized for the welcome and ready cards, and behind the error card it bleeds off the edge.
let brainDown = false;

function stepCards(n) {
  const ids = STEP_CARDS[n].slice();
  if (n === 4 && detail) ids.push(detail);
  return ids;
}

function applyStep() {
  const ids = stepCards(step);
  document.querySelectorAll(".card").forEach((el) => {
    // The brain's question, and a brain that did not start, are true of every step: a card
    // that only appears on one of them is a card the person never reaches.
    if (el.id === "card-consent" || el.id === "card-brain") return;
    el.classList.toggle("hidden", ids.indexOf(el.id) === -1);
  });
  // The wallpaper belongs to the two screens that end in empty space, and to neither of
  // them while the brain is down.
  document.body.classList.toggle("wall", !brainDown && (step === 0 || step === STEP_CARDS.length - 1));
  document.querySelectorAll("#rail .step").forEach((b, i) => {
    b.classList.toggle("on", i === step);
    b.classList.toggle("done", i < step);
  });
  const back = $("backbtn");
  if (back) back.classList.toggle("hidden", step === 0);
  const next = $("nextbtn");
  if (next) next.textContent = step === STEP_CARDS.length - 1 ? "Done" : "Next";
}

function showStep(n) {
  step = Math.max(0, Math.min(STEP_CARDS.length - 1, n));
  applyStep();
  if (step === 1) loadMics();
  window.scrollTo({top: 0, behavior: "smooth"});
}

document.querySelectorAll("#rail .step").forEach((b) => {
  b.onclick = () => showStep(Number(b.dataset.step));
});

// A step can be linked to: the page is the same page, so "#step=3" opens the step that
// holds the brain. It is how a check, a screenshot or a person's bookmark lands on the
// screen it names instead of the first one.
{
  const asked = (location.hash.match(/step=(\\d)/) || [])[1];
  if (asked !== undefined) setTimeout(() => showStep(Number(asked)), 0);
}

function loadMics() {
  fetch(BASE + "/api/mics", {cache: "no-store"}).then((r) => r.json()).then((d) => {
    const pick = $("micpick");
    const sel = $("micdev");
    sel.innerHTML = "";
    (d.devices || []).forEach((dev) => {
      const o = document.createElement("option");
      o.value = String(dev.index);
      o.textContent = dev.name;
      sel.appendChild(o);
    });
    pick.classList.toggle("hidden", !d.available);
    $("michear").disabled = !d.available;
    text("micwhy", d.available
      ? "Pick the microphone you speak into, then say a sentence and press the button."
      : d.why);
  }).catch(() => {
    $("michear").disabled = true;
    text("micwhy", "Drishti is not answering on this page. Nothing was measured.");
  });
}

$("michear").onclick = async () => {
  const button = $("michear");
  button.disabled = true;
  text("micnote", "Listening for two seconds&hellip;");
  $("micfill").style.width = "0%";
  const device = Number($("micdev").value);
  const data = await post("/api/mic", {device: Number.isFinite(device) ? device : null, seconds: 2.0});
  button.disabled = false;
  if (data.error) { text("micnote", data.error); return; }
  const peak = Number(data.peak || 0);
  $("micfill").style.width = Math.min(100, Math.round(peak * 300)) + "%";
  text("micnote", data.why || "");
};

$("welcomego").onclick = () => showStep(1);
$("welcomeskip").onclick = () => showStep(STEP_CARDS.length - 1);
$("finish").onclick = () => { location.href = BASE + "/"; };
$("backbtn").onclick = () => showStep(step - 1);
$("nextbtn").onclick = () => showStep(step + 1);

function renderDetail() {
  const ready = state && state.model.ready;
  $("card-task").classList.toggle("hidden", !ready);
  // Kept open while a speech model can still be fetched: the voice row lives in this
  // card because a speech model is something the brain thinks with, not a task, and a
  // card that hides it the moment the chat model is ready hides the one thing left to do.
  const voice = !!(state && state.speech && state.speech.fetch);
  $("card-model").classList.toggle("hidden", !!ready && !voice && detail !== "card-model" && state.model.kind !== "demo");
  for (const id of ["card-phone", "card-hotkey"]) {
    $(id).classList.toggle("hidden", id !== detail);
  }
  applyStep();  // a step owns the screen; a detail row opens the step that holds it
}

function openDetail(id) {
  detail = id;
  renderDetail();
  $(id).scrollIntoView({block: "nearest", behavior: "smooth"});
}

document.querySelectorAll("button[data-detail]").forEach((row) => {
  row.onclick = () => openDetail(row.dataset.detail);
});

function closePanel() {
  const native = window.pywebview?.api;
  if (native?.close_setup_window) {
    native.close_setup_window().catch(() => text("closetext", "Use the window’s close button."));
    return;
  }
  try { window.close(); } catch (e) { /* browser tabs need their own close button */ }
  text("closetext", "You can close this browser tab.");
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
  // The reading is taken when the page starts, not when this poll is answered, so the
  // first paint has no answer yet. Saying "checking" is the truth; an empty "missing:"
  // line would read as a machine with nothing wrong and nothing measured.
  if (m.measuring) { box.textContent = "Checking what this machine has…"; return; }
  box.textContent = "This machine is missing: " + (m.missing || []).join("; ");
}

async function actOnTask(action, taskId, button) {
  // One press, one event. A refusal comes back in the session's own words instead of a
  // button that looks pressed and changed nothing.
  button.disabled = true;
  try {
    const data = await post("/api/task", {action: action, task_id: taskId});
    if (data && data.accepted === false && data.error) {
      const line = document.createElement("p");
      line.className = "bad";
      line.textContent = data.error;
      button.closest("li").appendChild(line);
    }
  } finally {
    button.disabled = false;
  }
}

function renderTask(t) {
  const box = $("said");
  box.innerHTML = "";
  if (!t) return;
  const hasTask = (t.tasks || []).length > 0;
  // The session's own record of why it stopped. A session whose connection is gone is not
  // starting: it cannot start a request, and it cannot carry one out.
  const dropped = t.closed
    ? "Drishti lost the connection to this session, so this request did not finish. " + restartSentence()
    : "";
  if (t.status === "not_connected" || t.status === "unread" || t.status === "starting" || t.status === "unreachable" || (!hasTask && !(t.errors || []).length)) {
    const status = document.createElement("p");
    status.className = "muted";
    status.textContent = t.status === "not_connected"
      ? dropped
      : t.status === "unreachable"
      ? unreachable
      : t.status === "unread"
        ? "Drishti couldn't read the task result. Check the app you asked it to use."
        : t.status === "starting" ? "The task session is still starting." : "No tasks yet.";
    box.appendChild(status);
  }
  const error = (t.errors || []).at(-1);
  if (dropped && t.status !== "not_connected") {
    const lost = document.createElement("p");
    lost.className = "bad";
    lost.textContent = dropped;
    box.appendChild(lost);
  }
  if (error) {
    const message = document.createElement("p");
    message.className = "bad";
    message.textContent = error;
    box.appendChild(message);
  }
  const ul = document.createElement("ul");
  (t.tasks || []).slice(-4).forEach((task) => {
    const li = document.createElement("li");
    const name = document.createElement("span"); name.textContent = task.title || "(no title)";
    const st = document.createElement("span"); st.className = "st " + (task.state || ""); st.textContent = task.state || "";
    li.appendChild(name); li.appendChild(st);
    // A list a person can see and cannot act on is a reading, not a control surface.
    // Each press is one of the brain's own three task events, sent by this session.
    if (task.task_id !== null && task.task_id !== undefined) {
      [["activate", "Run again"], ["dismiss", "Dismiss"], ["finish", "Done"]].forEach((pair) => {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "task-act";
        button.textContent = pair[1];
        button.addEventListener("click", () => actOnTask(pair[0], task.task_id, button));
        li.appendChild(button);
      });
    }
    ul.appendChild(li);
  });
  if (ul.children.length) box.appendChild(ul);
  if (t.said && t.said.length) {
    const said = document.createElement("div");
    said.className = "muted";
    said.style.marginTop = "8px";
    said.textContent = t.said.slice(-2).join(" ");
    box.appendChild(said);
  }
}

function renderSpeech(speech, pull) {
  // The size is on the button, and it comes from the panel's own reading of the model
  // catalog - so it is on the page before the press, not after it. A progress line with
  // no size is how a 186 MB download reads as a hang.
  const fetch = speech.fetch || "";
  const running = pull.state === "running";
  const done = pull.state === "done";
  $("voiceinstall").classList.toggle("hidden", !fetch || done);
  if (fetch) {
    $("voicefetch").textContent = "Download " + (speech.fetch_label || fetch)
      + (speech.mb ? " (" + speech.mb + " MB)" : "");
    $("voicefetch").disabled = running;
  }
  $("voiceprogress").classList.toggle("hidden", !running);
  if (running) {
    const percent = Math.max(0, Math.min(100, pull.percent || 0));
    $("vfill").style.width = percent + "%";
    $("vpct").textContent = percent + "%";
  }
  let note = "";
  if (pull.state === "failed") note = pull.error || "The download stopped. Try again.";
  else if (done) note = "The model is on this PC. Hold the keys and say what you want.";
  else if (running) note = "Downloading, " + (pull.percent || 0) + " percent. It is not hung.";
  text("voicenote", note);
}

function renderLocal(l, pull) {
  if (!l) return;
  // Same as the machine row: the answer arrives on a later poll, and until it does the
  // page says it is looking rather than offering an install nobody asked for.
  if (l.measuring) {
    $("localwhat").textContent = "Checking whether Ollama is on this PC…";
    $("getollama").classList.add("hidden");
    $("download").classList.add("hidden");
    const waiting = $("localupgrade");
    if (waiting) waiting.textContent = "";
    return;
  }
  const name = (l.spec || "").replace(/^ollama:/, "");
  const what = $("localwhat");
  const size = l.gb ? ` (${l.gb} GB)` : "";
  const downloaded = pull && pull.state === "done";
  const install = !l.installed && !l.error;
  $("getollama").classList.toggle("hidden", !install);
  $("download").classList.toggle("hidden", !l.running || l.has || downloaded || l.offline);
  $("download").textContent = "Download " + name + size;
  if (l.error) {
    what.textContent = "Drishti couldn't check Ollama. Open Ollama from Start, then press Check again.";
  } else if (install) {
    what.textContent = "Install and open Ollama, then come back here and press Check again.";
  } else if (!l.running) {
    what.textContent = "Open Ollama from Start, then press Check again.";
  } else if (!l.has && l.offline) {
    what.textContent = "Offline mode is on, so downloads are off. Practice still works.";
  } else if (!l.has && !downloaded) {
    what.textContent = "Download " + name + size + " to run tasks on this PC. This can take several minutes.";
  } else {
    what.textContent = "The model is on this PC. Press Check again to find it.";
  }
  const running = pull && pull.state === "running";
  $("progress").classList.toggle("hidden", !running);
  if (running) {
    $("fill").style.width = (pull.percent || 0) + "%";
    $("pct").textContent = (pull.percent || 0) + "%" + ((pull.last && pull.last.length) ? " - " + pull.last[pull.last.length - 1] : "");
    $("download").disabled = true;
  } else {
    $("download").disabled = false;
    if (pull && pull.state === "done") $("localnote").textContent = "Download finished. Choose Check again to find the model.";
    else if (pull && pull.state === "failed") $("localnote").textContent = pull.error || "The download stopped. Check that Ollama is open and you’re online, then try again.";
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
  // The heading and the choice are one thing: a card that says "hold these three keys"
  // over a double tap would be telling the person to do something that cannot work.
  const chosen = s.hotkey_name || "ctrl+alt+space";
  $("hotkeychoice").value = chosen;
  $("hotkeyhead").textContent = chosen === "double-ctrl" ? "Tap Ctrl twice" : "Hold these three keys";
  // A chord Windows refused is the whole product not working, and the person is looking at
  // a card telling them to press it. The client knows, so the card says it - and the card
  // is already the place with the two ways out: the eye, and another chord below.
  // A brain that would not start is the one failure with nothing to press: the page stays
  // up and says it, with the two things the person can do - another attempt, and quit.
  const brain = s.brain || {};
  const down = brain.running === false;
  brainDown = down;
  $("card-brain").classList.toggle("hidden", !down);
  if (down) {
    text("brainsentence", brain.sentence || "Drishti's brain did not start, so nothing can run yet.");
    text("braindetails", brain.details || "");
    $("card-brain").classList.remove("hidden");
  }
  const live = s.hotkey_live || {};
  // Both presets are read by the one keyboard hook, so a hook Windows refused takes the
  // choice with it: the card hides it rather than offering a chord that cannot work.
  const choosable = live.choosable !== false;
  $("hotkeyrow").classList.toggle("hidden", !choosable);
  if (live.installed === false) {
    $("hotkeynote").textContent = live.sentence || "The chord is not working on this machine. Click the eye to open Drishti.";
    $("card-hotkey").classList.remove("hidden");
  } else if (!$("hotkeynote").textContent) {
    $("hotkeynote").textContent = "";
  }
  renderSteps(s.steps);
  renderMachine(s.machine);
  const pr = s.practice || {available: false};
  const status = $("herostatus");
  const next = $("firstnext");
  if (s.complete && s.mode === "drive" && s.model.kind !== "demo") {
    next.textContent = "First task finished. Check the result in the app you asked Drishti to use.";
  } else if (s.model.kind === "demo") {
    next.textContent = "Scripted preview is on. It will not click anything. Turn it off below before running desktop tasks.";
  } else if (s.mode !== "drive" && s.model.ready) {
    next.textContent = "This run can make a plan, but will not click or type in other apps.";
  } else if (s.model.ready) {
    next.textContent = "Model ready. Type a task below.";
  } else if (s.model.offer) {
    next.textContent = "Found a model on this PC. Choose Use this model below.";
  } else {
    next.textContent = "Practice needs no model and installs nothing. A task on your desktop needs one, below.";
  }
  status.textContent = next.textContent;
  renderConsent(s.consent);
  renderPractice(pr);
  $("demo").textContent = s.model.kind === "demo" ? "Turn off scripted preview" : "Enable scripted preview";
  renderModel(s.model);
  text("modelvalue", s.model && s.model.kind === "measuring" ? "checking…" : (s.model && s.model.ready ? (s.model.label || "ready") : "not set"));
  text("pairvalue", s.phone && s.phone.paired ? ("paired: " + (s.phone.label || "your phone"))
    : (s.phone && s.phone.started ? "waiting for your phone" : "not paired"));
  text("hotkeyvalue", (s.hotkey || []).join(" + "));
  const speech = s.speech || {};
  text("voiceroute", speech.detail || "Could not check voice setup. You can still type.");
  // The chord is the hotkey card's promise, so this reads the same reading it does: a voice
  // line that told a person to hold three keys on a machine where Windows refused the hook
  // was the morning's lie in a second place.
  const chord = (s.hotkey_live || {}).installed;
  text("voicespeak", chord === false
    ? "The keys cannot call it on this machine, so click the eye to open Drishti and type there."
    : (chord === true ? "Hold Ctrl + Alt + Space to speak, or type below." : "Type below."));
  text("hotkeyvoice", speech.detail || "Could not check voice setup. You can still type.");
  text("voicecommand", speech.command || "");
  $("voicecmd").classList.toggle("hidden", !speech.command);
  renderSpeech(speech, s.speechpull || {});
  renderLocal(s.local, s.pull);
  renderPhone(s.phone);
  renderTask(s.task);
  renderDetail();
  // The button says what it does. It closes the page; it does not finish setup,
  // which only a request that worked can do.
  const done = $("done");
  if (s.closed) { done.textContent = "Closed"; done.disabled = true; }
  else { done.textContent = s.complete ? "Done" : "Close for now"; done.disabled = false; }
  renderReady(s.ready);
  renderDownload(s.pull);
  renderGate(s);
  $("chip").className = s.complete ? "on" : (s.model.ready ? "on" : "");
  text("chip", s.model.kind === "measuring" ? "checking…" : (s.model.kind === "demo" ? "scripted preview" : (s.model.ready ? "model ready" : "first run")));
}

function renderDownload(pull) {
  // A download never blocks the walk, and it never claims to be finished either. The
  // puller's own state decides the sentence, so "ready" is only said by the model row.
  const line = $("downloadline");
  if (!line) return;
  const state = pull && pull.state ? String(pull.state) : "idle";
  if (state === "running") {
    const pct = Math.max(0, Math.min(99, Math.round(Number(pull.percent || 0))));
    text("downloadline", "The model is still downloading (" + pct + "%). You can keep going - this page says ready when it is, and nothing here waits for it.");
  } else if (state === "failed") {
    text("downloadline", "The download stopped: " + (pull.error || "no reason given") + ". Press Download the model to try again, or use a key instead.");
  } else if (state === "done") {
    text("downloadline", "The model finished downloading. Check again on the model screen to use it.");
  } else {
    text("downloadline", "");
  }
}

function renderReady(r) {
  // Three numbers, then the verdict. The person is deciding whether to spend disk and an
  // afternoon, so the numbers are the decision and the sentence is what they mean.
  const box = $("readynumbers");
  if (!box) return;
  box.innerHTML = "";
  // The readings are taken off the request path, so the first poll has none of them yet.
  // That is not the same thing as a machine whose numbers could not be read, and the
  // sentence below would say the wrong one of the two.
  if (r && r.measuring) {
    text("readysteps", r.why || "Reading this machine's numbers.");
    return;
  }
  if (!r || (!r.memory_gb && !r.disk_free_gb)) {
    text("readysteps", "The numbers for this machine could not be read. The model still downloads; the size is on the model screen.");
    return;
  }
  const rows = [
    ["Memory", r.memory_gb ? r.memory_gb + " GB (" + r.memory_free_gb + " GB free now)" : "could not be read"],
    ["Free disk", r.disk_free_gb ? r.disk_free_gb + " GB" : "could not be read"],
    ["The model", r.model_gb ? r.model_gb + " GB" : "none chosen yet"]
  ];
  rows.forEach((pair) => {
    const li = document.createElement("li");
    li.textContent = pair[0] + ": " + pair[1];
    box.appendChild(li);
  });
  text("readysteps", r.why || "");
}

function renderGate(state) {
  // The promise is only worth showing if the build keeps it: the gate lives in the
  // client's confirmation path, and this says whether that path is in this run.
  const gate = $("gateproof");
  if (!gate) return;
  const m = state && state.mode ? String(state.mode) : "";
  text("gateproof", m === "dry-run"
    ? "This run is a dry run: it plans and does not act, so the gate cannot fire here. In drive mode it asks before anything that cannot be undone."
    : "The gate is on: an action that cannot be undone asks you first, in this run.");
}

function renderConsent(c) {
  // The brain asked and is waiting: the card stays until the person answers, because
  // closing the page is not an answer and nothing has been looked at yet.
  const needed = !!(c && c.needed);
  $("card-consent").classList.toggle("hidden", !needed);
  $("card-consent").dataset.consentId = needed ? c.consent_id : "";
  if (needed) $("consentlines").textContent = (c.lines || []).join("\\n");
}

let unreachable = "";

function restartSentence() {
  // Same rule as the unreachable sentence: the server says how this build restarts,
  // because a checkout has no Start entry to send anyone to.
  const r = (state && state.reconnect) || {};
  return r.restart || "start Drishti again when you are ready.";
}

function sayUnreachable() {
  // The sentence is the server's (`reconnect()` in setup.py), because only the server
  // knows whether this build is the installed one. The fallback is for the first load,
  // before any state has arrived: it names no menu and gives no order, because at that
  // moment nothing here knows what this machine has.
  const r = (state && state.reconnect) || {};
  unreachable = r.sentence || "Drishti is not answering on this PC yet.";
  text("firstnext", unreachable);
  text("firstreconnect", r.command ? ("Start it with: " + r.command) : "");
  $("firstreconnect").classList.toggle("hidden", !r.command);
  $("retry").classList.remove("hidden");
  // "Checking voice setup…" is a spinner for a process that is not running: while the
  // page cannot reach Drishti, the voice line says what is true - it cannot be checked -
  // instead of describing a check that will never finish.
  text("voiceroute", "Voice cannot be checked until Drishti answers.");
  text("hotkeyvoice", "Voice cannot be checked until Drishti answers.");
  // The same truth in the first-task area: it said "The task session is still starting"
  // for the same condition, which is two places disagreeing about one fact.
  renderTask({status: "unreachable"});
}

async function load() {
  if (actionsPending || pollPending) return;
  pollPending = true;
  const generation = ++pollGeneration;
  try {
    const r = await fetch(BASE + "/api/state", {cache: "no-store"});
    if (!r.ok) throw new Error();
    const data = await r.json();
    if (generation === pollGeneration) {
      unreachable = "";
      $("retry").classList.add("hidden");
      $("firstreconnect").classList.add("hidden");
      render(data);
      applyStep();
    }
  } catch (e) {
    if (generation === pollGeneration) sayUnreachable();
  } finally {
    pollPending = false;
  }
}

async function post(path, body) {
  ++pollGeneration;
  ++actionsPending;
  try {
    const r = await fetch(BASE + path, {
      method: "POST", cache: "no-store",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(body || {})
    });
    const data = await r.json();
    if (data.state) render(data.state);
    return data;
  } catch (e) {
    sayUnreachable();
    return {error: unreachable};
  } finally {
    --actionsPending;
  }
}

$("consentyes").onclick = async () => {
  $("consentyes").disabled = true;
  const data = await post("/api/consent", {approved: true, consent_id: $("card-consent").dataset.consentId});
  $("consentyes").disabled = false;
  $("consentnote").textContent = data.answered
    ? "Answer sent. Your task can now start."
    : "That question is not open any more.";
};

$("consentno").onclick = async () => {
  const data = await post("/api/consent", {approved: false, consent_id: $("card-consent").dataset.consentId});
  $("consentnote").textContent = data.answered
    ? "Nothing was looked at. It asks again the next time it needs to."
    : "That question is not open any more.";
};

document.querySelectorAll("#rowlist .row").forEach((row) => {
  const was = row.onclick;
  row.onclick = (event) => {
    detail = row.dataset.detail;
    showStep(row.dataset.detail === "card-model" ? 3 : 4);
    if (was) was.call(row, event);
  };
});

$("practice").onclick = () => { location.href = BASE + "/practice"; };

$("recheck").onclick = $("check").onclick = async () => {
  $("check").disabled = $("recheck").disabled = true;
  text("checknote", "Checking…");
  const data = await post("/api/check");
  text("checknote", data.error || (data.state?.model?.offer ? "Model found. Choose Use this model above." : "Check complete."));
  $("check").disabled = $("recheck").disabled = false;
};

$("uselocal").onclick = async () => {
  const spec = $("uselocal").dataset.spec || "";
  $("uselocal").disabled = true;
  const data = await post("/api/use-local", {spec});
  $("uselocal").disabled = !!data.saved;
  const saved = $("saved");
  saved.classList.remove("hidden");
  saved.textContent = data.saved
    ? ("Model set. " + restartSentence())
    : ("Could not save it: " + (data.error || "no reason given"));
};

$("pair").onclick = async () => { $("pair").disabled = true; await post("/api/phone"); };

$("run").onclick = async () => {
  // Pressing Run while the page cannot reach Drishti tries the connection first and then
  // runs: the person who has just started the brain gets their task, not a sentence
  // telling them the connection is down when it is now up.
  if (unreachable) {
    await load();
    if (unreachable) return;
  }
  const ask = $("ask").value.trim();
  const note = $("note");
  note.className = "";
  if (!ask) { note.textContent = "Type what you want Drishti to do first."; return; }
  sending = true;
  $("run").disabled = true;
  const data = await post("/api/say", {text: ask});
  if (!data.accepted) { note.className = "bad"; note.textContent = data.error || "it was not accepted"; }
  else { note.textContent = "Request sent. Watch for a permission prompt or a result below."; $("ask").value = ""; }
  sending = false;
  $("run").disabled = !state?.model?.ready;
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
  if (!data.started) { $("localnote").textContent = data.error || "Could not start the download. Open Ollama and try again."; $("download").disabled = false; }
};

$("voicefetch").onclick = async () => {
  $("voicefetch").disabled = true;
  const data = await post("/api/speech", {begin: true});
  if (!data.started) {
    $("voicenote").textContent = data.error || "The download could not start. You can still type.";
    $("voicefetch").disabled = false;
  }
};

$("retry").onclick = async () => {
  $("retry").disabled = true;
  text("firstnext", "Checking…");
  await load();
  $("retry").disabled = false;
};

$("demo").onclick = async () => {
  const enabled = state?.model?.kind !== "demo";
  const data = await post("/api/use-demo", {enabled});
  const note = $("demonote");
  note.textContent = data.saved
    ? (enabled ? ("Preview set. " + restartSentence() + " It will follow a fixed script and click nothing.")
      : ("Preview disabled. " + restartSentence() + " It will use a real model."))
    : (data.error || "the demo could not be saved");
};

$("usekey").onclick = async () => {
  const data = await post("/api/use-key", {key: $("key").value});
  const note = $("keynote");
  if (data.saved) {
    $("key").value = "";
    note.textContent = ("Key saved. " + restartSentence());
  } else {
    note.textContent = data.error || "the key was not saved";
  }
};

$("usehotkey").onclick = async () => {
  const data = await post("/api/hotkey", {name: $("hotkeychoice").value});
  const note = $("hotkeynote");
  if (data.saved) {
    note.textContent = "Saved. It takes effect the next time Drishti starts.";
  } else {
    note.textContent = data.error || "that was not saved";
  }
};

$("braintry").onclick = async () => {
  $("braintry").disabled = true;
  const data = await post("/api/brain/retry");
  text("braindetails", data.asked ? "Trying again. This takes a few seconds." : (data.error || "That was not asked."));
  $("braintry").disabled = false;
};

$("quit").onclick = async () => {
  $("quit").disabled = true;
  const data = await post("/api/quit");
  if (data.accepted) {
    text("firstnext", "Drishti is quitting. " + restartSentence());
    closePanel();
    return;
  }
  text("firstnext", data.error || "Drishti isn't ready to quit yet. Wait a moment and try again.");
  $("quit").disabled = false;
};

$("done").onclick = async () => {
  const data = await post("/api/done");
  if (data.error) { text("closetext", data.error); return; }
  closePanel();
};

load();
setInterval(load, 1500);
</script>
</html>
"""


def _tokens() -> str:
    """The page's colours, read from the palette the pill and the panel already use.

    The setup page had its own accent - a mint that exists nowhere else in the product -
    which is how a second theme starts. Nothing here is picked by eye: the ink, cream,
    marigold, kumkum and leaf come from `drishti.brand`, and the washes are that same
    cream or marigold at an alpha, so a surface cannot drift away from the palette.
    """
    r, g, b = brand.rgb(brand.CREAM)

    def cream(alpha: float) -> str:
        return f"rgba({r},{g},{b},{alpha})"

    ar, ag, ab = brand.rgb(brand.MARIGOLD)
    return (
        f"color-scheme: dark; --ink:{brand.INK}; --card:{cream(0.05)}; --line:{cream(0.14)}; "
        f"--text:{brand.CREAM}; --dim:{cream(0.62)}; --accent:{brand.MARIGOLD}; "
        f"--accent-wash:rgba({ar},{ag},{ab},0.16); --leaf:{brand.LEAF}; "
        f"--warn:{brand.MARIGOLD}; --bad:{brand.KUMKUM}; --code:{cream(0.06)};"
    )


PAGE = PAGE.replace("__TOKENS__", _tokens())
