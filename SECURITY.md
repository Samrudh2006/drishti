# Security

Drishti reads your screen and injects input into your computer. That is the whole
product, so its security properties are not a footnote: they are the reason the
code is shaped the way it is. This file says how to report a problem and what the
code already guarantees, with the file each guarantee lives in.

## Reporting a problem

Report it privately, never in a public issue.

1. Open the repository's **Security** tab and choose **Report a vulnerability**.
   That opens a private advisory only you and the maintainer can read.
2. If that page offers you no form, open an issue that says only that you have a
   security report and asks for a private channel. Put no details, no reproducer
   and no screenshot in it.

Include the version or commit, the mode you were in (dry run or background), the
provider you had configured, and the smallest thing that reproduces it. Redact
keys and anything on screen you would not publish.

This is a pre-alpha project maintained by one person. There is no service-level
promise and no bug bounty. **A report gets a first response within 14 days** - a first
response, not a fix: what the fix needs depends on the defect, and promising a deadline
for one would be a promise this project cannot keep. **Release notes name any publicly
known, CVE-assigned vulnerability a release fixes**, with the identifier, so a person
upgrading can see what changed and why. A fix lands with a test that fails without it.

## What the code already guarantees

### The control channel is loopback only, and every request carries a token

`drishti serve --host` defaults to `127.0.0.1`, so the brain is not on a routable
address unless you put it there (`src/drishti/cli.py`). The control channel is a
unix socket in `~/.drishti` with mode 0700 on POSIX. Windows has no asyncio unix
server, so there it is a loopback TCP port whose port and a random per-run token
go to `~/.drishti/control-<port>.json`, protected by the user profile's ACLs, and
every request must carry that token; the comparison is constant time
(`src/drishti/server/__init__.py`). The token dies with the run.

### Every command passes a gate that fails closed

`src/drishti/engine/safety.py` decides allow, ask or refuse before a line runs,
in an order where each step can only make the answer stricter:

1. **Hard deny.** Shell text that would run a downloaded script, or type a
   command into a terminal, is refused outright. No score, no confirmation, no
   user override.
2. **Always ask.** The key combinations that delete files, the ones that send a
   message, and typed text with a line break in it, which presses Return in
   whatever app has focus.
3. **The risk score** from the decider, for the verbs that can change something.
4. **The name floor.** A target whose own name says send, submit, delete, pay or
   credentials asks even when the score is low.

A low score never overrides 1, 2 or 4. A broken decider, meaning no answer, a
score that is NaN or out of range, asks rather than reading as no risk. The fast
path that skips the decider for a plain line into an ordinary named field also
fails closed: a name with a digit, a one-letter name, no name, an uncovered
script or any risk word takes the normal path. In a live session, turning
confirmations off only skips an eligible low/medium-risk prompt to focus an
ordinary named accessibility text field, and only if the decision is recorded
in task history. Required confirmations and hard denies still apply.

### A provider that cannot be locked down is refused

`src/drishti/engine/provider/chatgpt.py` refuses a provider it cannot lock down
before a thread starts, rather than running with the restriction silently off.

### Speech that was not addressed to it does not start a task

`src/drishti/audio/voice.py` fails closed: speech nobody judged as addressed to
Drishti never starts a task.

### A frame that cannot be proved is not built

`clients/linux/src/windows.rs` builds no frame rather than an unproven one. A
window shows only after the compositor reports it redrew every part since its
pixmap was made.

## What leaves your machine

- **The screen and the control table go to the model provider you configure.**
  The default is a hosted provider, `openrouter:google/gemini-3.1-flash-lite`,
  read from `OPENROUTER_API_KEY`. If nothing should leave the machine, configure a
  local model; the README's "What it needs from you" section lists the options.
  Typing and the direct file tools need no provider at all.
- **Keys live in the environment, never in a config file.** `%APPDATA%\drishti\`
  on Windows and `~/.config/drishti/` elsewhere hold settings, notes and the
  control token, not credentials.
- **The camera is never automatic.** It turns on only when you ask, shows an
  indicator while it is on, and turns off with the task.
- **The run log is local.** `src/drishti/telemetry.py` writes one JSONL file per
  session and says so at the top of the module: nothing ever leaves the machine.
  Frames are never stored, only their sizes and timestamps, but typed text is, so
  the directory is created 0700 and every file 0600. It is written when session
  logging is on (`--runs-dir`, `DRISHTI_RUNS_DIR`), and `drishti replay` and the
  benchmark read it back.
- **No analytics and no third-party telemetry.** Nothing in this tree reports to a
  service the user did not configure as a model provider.

## Not a security problem

- **The model proposed a wrong action.** That is what the gate and the
  confirmation are for, and it is a quality issue, not a vulnerability. It becomes
  one the moment it gets past the gate, and then it is the most interesting report
  you can send.
- **The client is not code-signed.** Windows warns on the first run by design; the
  README says what those two screens are and that the hash to check is published
  beside the download.
- **A key you pasted into a chat, an issue or a screenshot.** Rotate it, then tell
  the maintainer it is exposed. Do not send the key.

## Supported versions

`main` only. There is no released line with backported fixes; the newest commit is
the supported one.
