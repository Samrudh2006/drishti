# Changelog

Newest first. Versions follow the tags in this repository.

## Unreleased

- **The client drives on macOS.** `actor_mac.py` is the third actor and the last piece
  of macOS support: the same five verbs as Windows and Linux, reached by inheriting
  `DesktopActor` rather than copying its grammar, with `open -a` to launch an app,
  Quartz's window list to find it, CGEvent to click and type, and AX to raise a window
  and to read the field back. `client/dispatch.py` answers darwin with it, so a Mac
  client is a driving client instead of a dry-run one - once the Accessibility grant is
  there, because without it macOS drops what we post and the client is handed no actor
  at all. **Unexecuted on a Mac:** all of it. The decisions are proved against a fake
  Quartz and a fake AX layer on every runner, and `scripts/ci/macos_desktop_check.py`
  measures on a real macOS runner what a machine with nobody at it can establish. The
  client drives on macOS through this path; it has not been executed on a Mac, and the
  runner cannot execute it because the Accessibility grant needs a person. One run of
  that script on a Mac with the grants turns that column into a proof.
- **Linux and macOS, in our own Python.** macOS now has the three pieces the Windows
  client has, written fresh rather than ported: `structure/ax_mac.py` walks the AX tree
  into the same numbered vocabulary UI Automation and AT-SPI fill, `act/macos.py` posts
  clicks, keys and unicode text as CGEvents, and `act/ax.py` reads the focused control's
  value back. `structure/reader.py` and `act/backend.py` answer darwin with those, so a
  session on a Mac reads named controls and acts on them the way it does elsewhere.
  Linux's half of the same claim is now proved end to end: `tests/test_named_control_linux.py`
  reads a real GTK window's tree, resolves the name "Save" with the product's own
  resolver, clicks that element's box with XTest, and the button's own callback writes
  the marker file; a second test types a line into the entry found the same way and
  reads it back over AT-SPI. **Unexecuted on the machine this was built on:** the macOS
  tree read, press and typing, because all three need the Accessibility grant and this
  is not a Mac. The decisions are proved against a fake AX layer on every runner, and
  `scripts/ci/macos_desktop_check.py` measures on a real macOS runner what a machine
  with nobody at it can establish - frameworks, displays, the real pyobjc bindings our
  backend calls, and that the product refuses in words where macOS would silently drop
  a posted event. Running that script on a Mac with the grants is the one step left.
  Method and limits: `docs/PLATFORMS.md`.

- **Closing is in the same lane as opening, and asks first.** "close chrome",
  "notpad close chey", "క్లోజ్ చెయ్", "बंद करो" - no model and no plan, but nothing is
  closed until he says yes, because open can be undone and close cannot. An app with
  several windows says how many and asks rather than choosing; a force close has its
  own question and is never the fallback for a close that did not work; and the app's
  own "save changes?" dialog is his answer to give, so the close stops there and says
  so rather than pressing a button. `drishti open --selftest` now covers the close
  phrasings too. **Unexecuted on the machine this was built on:** `EnumWindows`,
  `PostMessage(WM_CLOSE)` and `TerminateProcess`. Method and limits: `docs/CLOSING.md`.
- **Opening things is a fast path, not a plan.** `src/drishti/opening.py` resolves a
  spoken name to the program, the site, the Windows settings page or the folder it is,
  and the instant lane writes that one line: no model, no screenshot, no click. It
  answers the way he talks - "crome", "notpad", "yutub", "settigs", in Telugu script
  and Hindi script as well as English - because the match is on the consonants, which
  is what survives an accent. A wrong launch is worse than a refusal, so the fuzzy
  match is bounded: a name must be exact, clearly the best, or a close misspelling of
  exactly one thing, and anything else is a question or a sentence. The installed-app
  list is scanned once a day and cached. `drishti open "crome"` resolves without
  opening; `drishti open --selftest` runs 40 real phrasings against this machine and
  names the ones that did not resolve. **Unexecuted on the machine this was built on:**
  `os.startfile` and the scan of a real Windows Start Menu, App Paths and install roots.
  The tables, the matching, the sentences and the caching are tested; the two syscalls
  are not. Method and limits: `docs/OPENING.md`.
- **Music and video are a lane of their own.** A media command no longer goes to the
  planner: the media keys change playback with nothing focused, and a named song on
  YouTube is the top result's `watch?v=` URL, read from YouTube's own search page and
  opened, so the player starts it. Spotify and YouTube Music open their own search,
  and Spotify's confirm key is pressed only when Spotify owns the focus. Every path
  ends at the system media session, so a track it cannot see is reported as the search
  it opened rather than claimed. `drishti media --selftest [--keys]` runs 38 spoken
  commands in four languages and prints the route, the cost and the outcome of each.
  Measured on the build box: the YouTube search page in 621-886 ms with the right top
  result, including a Telugu-script and a Hindi-script query. **Unexecuted on the machine
  this was built on:** `SendInput` for the media keys, the SMTC read, the foreground
  check and `os.startfile`. The routing, the arithmetic and the sentences are tested;
  those four syscalls are not. Method and limits: `docs/MEDIA.md`.

- **Practice**: a first-run canvas with no model key, no network and no permission, so
  the first thing a person meets is the product working rather than five steps of setup.
  Three lessons - hold the keys, say what you want, watch it press the control you named -
  resolved by the same resolver the product clicks with, over boxes the page measured
  itself. It writes `practice.json` with the number that matters, install to first
  completed task, and what that number was anchored to. `--practice` runs it; the
  installer now records when the install finished. Method and limits: `docs/PRACTICE.md`.
- `drishti journal`: the action journal read back in order, as text or as one
  self-contained page, with the hash chain checked line by line and every line that
  carries no frame evidence saying so. Read-only: it sends no input, calls no model,
  looks at no screen, and writes nothing but the page it was asked for.
- `drishti undo [--last N]`: the last action the agent took, or the last few, taken back through the same
  executor a live run uses. A typed line is reversed exactly - one backspace per character, the field read before
  the first press and after every one - and the reversal is written into the same hash-chained journal as its own
  line. A click, a key press, a drag, a scroll and an open cannot be taken back by this program, and each says so
  with its reason; a click that changed nothing is passed over, so the last thing still on the machine is the one
  before it.
- The action journal is kept for every served session, not only when `log_sessions` is on: it is the record of
  what the agent did and the file undo reads back. `log_sessions` still turns on its own per-session timing log.
- `docs/SCORECARD.md`: the 45 rows this project is measured on, each with the
  command, file, URL or run id behind it, and seven rows marked unmeasured
  rather than counted as passes.
- A `Makefile`, because `pyproject.toml`, `clients/rustfmt.toml` and
  `clients/deny.toml` all name a make target and the file did not exist.
- `CONTRIBUTING.md`, `SECURITY.md`, `CODE_OF_CONDUCT.md`, issue templates and a
  pull request template, so GitHub's community profile reads 100 instead of 42.
- CodeQL over python and rust, and Dependabot alerts without Dependabot pull
  requests: the repository's Contributors page has to show one name.
- `windows-zip.yml` builds one download that runs by itself and keeps it as an
  artifact, without publishing it.

## 0.1.0 - 2026-12-17

First Windows client build that passed the check.

- A frame is masked before it is encoded, and a password field it cannot rule
  out is not sent (226e1b7).
- The client stamps the frame's capture time, not its send time (8d119dd), so a
  stale frame delivered late is no longer evidence that the screen changed.
- The check can require the line the instruction asked for, so a transcript is
  not mistaken for the work (268845c).
- Disclosure covers every service that receives a screen, a word or a voice
  (9aef418).
- A cancelled task is recorded as stopped, not as done (96b00bb).
