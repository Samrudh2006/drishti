# The roadmap

One page: what works, what does not, and what is next. Read on 20 December 2026
against `main` at `2808048b`.

A row leaves this page when the work is in the tree with a test that fails
without it, and that test has been seen to fail. Nothing here carries a date,
because a date on an unbuilt thing is a promise nobody can keep.

## What works today

**Windows is the only platform a release ships for.** `Drishti-0.1.9-setup.exe`
was published on 19 December 2026, 93,707,517 bytes, with its `.sha256` beside
it. It is unsigned, so SmartScreen warns on the first run.

- **The packaged client drives a real desktop.** On a Windows Server 2025 CI
  runner it opened Notepad, typed a line, read that line back out of the live
  accessibility tree, clicked at a frame coordinate, and checked the pointer
  landed there. That is the `client-exe` workflow, green on the heads this
  release was cut from.
- **The plan you approve is the plan that runs.** A previewed task costs one
  model call instead of two, and a plan step that fails stops and asks rather
  than spending a call on a retry nobody approved.
- **A name is resolved before a pixel is asked for.** A described control is
  looked up in the accessibility tree first. When the name is wrong, a five-rung
  recovery ladder runs in order and stops to ask rather than guessing: on 208
  perturbed pairs recorded from the suite's own element tables, 206 recovered, 0
  asked, 2 missed, and 0 wrong and 0 guessed, both asserted zero in a test.
- **Speech is local.** The on-device recogniser takes Telugu and Hindi by
  default; English stays on whisper. On 30 pinned FLEURS clips the word error
  rate is 11.39% (Telugu), 9.51% (Hindi) and 7.69% (English), and on 8 kHz
  spontaneous conversation Telugu reads 42.68% script-normalised. Commands are
  not measured.
- **The suite runs.** On Linux at `7bd4092`: 7,230 passed, 64 skipped, about
  fourteen minutes.

**Linux** has capture, the AT-SPI element tree, pressing a named control, typing
(including Telugu, pasted through the clipboard and read back), and a rootless
tarball installer. All of it is proved under Xvfb with a real accessibility bus,
and the tarball was installed into a throwaway home and driven there. **No
release carries a Linux build yet.**

**macOS** has capture and accessibility code, and a CI job that runs the parts
that need no grant. It has no input backend and no build, so a green macOS run
says the suite runs on darwin, not that Drishti can drive a Mac.

## What does not work yet

- **It has never been driven by hand on a real laptop.** Every Windows run so
  far has been a CI runner with a scripted planner. This is the largest gap
  between the tests and the product.
- **The hotkey chord has never been seen working on a painted screen.** Nobody
  has held Ctrl+Alt+Space on a real desktop and watched the pill answer.
- **No session has painted the pill on a desktop.** The window paints and is
  proved to paint, and it excludes itself from screen capture on purpose, so
  there is no picture of it and no automated check can see it.
- **Voice has never met a microphone in this build**, and a confirmation has
  never been answered by a person.
- **The gate is red.** The last completed `ci` run on `main` (`760a9146`) failed
  on all three Linux jobs, all three Windows jobs and macOS, with `wheel` and
  `rust` green. A stranger reads that first.
- **There is no task-success number.** `evals/desktop/` holds 40 tasks, three
  phrasings each, and checkers that read real state. No model has been run
  against them, so the one number a person wants before installing does not
  exist.
- **Google's own markup is not proved** for the sheet or document route. Both
  are proved against a page with the same controls, not against a live Sheet or
  Doc.
- **A control the accessibility tree cannot name is a refusal**, not a fallback:
  a canvas, a game, and some Electron builds expose nothing to press.
- **Linux refuses input on Wayland**, has no per-monitor scaling on X11, and its
  client does not carry the voice loop or the pill yet.

## What is next

1. **A green gate on `main`.** One `ci` run that is green and not superseded,
   with every job's own conclusion recorded. Nothing else on this list is worth
   more: a red gate is the first thing a stranger reads.
2. **The two lanes that prove the engine drives a desktop.** `windows-engine`
   and `windows-session` are meant to show the engine driving a real Windows
   desktop end to end, and both have been red on recent heads. Until they are
   green, the engine half of that claim rests on `client-exe` alone.
3. **A task-success number.** Run `evals/desktop/` against a model on a Windows
   desktop and publish success with a Wilson interval, the failures by name, and
   the machine and the date, or publish a dated sentence saying what stopped it.
4. **A hand run on a real laptop**, recorded: the hotkey, the pill, a task that
   types into a real window, and one confirmation answered by a person.
5. **A control the tree cannot name.** A second route that runs only when the
   accessibility table does not land: propose a point, check it against the
   table and the frame before pressing, and make a point that lands on the wrong
   control visible to the next turn instead of reading as a success.
6. **The other two platforms.** macOS input and capture behind the same
   interfaces the Windows ones use, and a Linux build that carries the pill and
   the hotkey, each proved by a hand run and recorded.

The engineering plan behind these, with a size for each row and the test that
fails without it, is [`docs/ROADMAP.md`](docs/ROADMAP.md). The list of what is
known to be wrong right now is [`docs/known-faults.md`](docs/known-faults.md),
and what works on which platform, with the evidence for each row, is
[`docs/PLATFORMS.md`](docs/PLATFORMS.md).

## How to help

[`CONTRIBUTING.md`](CONTRIBUTING.md) is how a change lands here, including the
one rule this project has actually earned: a test that has never been seen to
fail is a claim, not a proof.
[`docs/GOOD-FIRST-ISSUES.md`](docs/GOOD-FIRST-ISSUES.md) lists the small, real
gaps, each with the file it lives in.

## Repository settings, for the person who owns it

These need administration access. A contents-only token cannot set them, so they
are written here to be pasted in one minute rather than remembered.

| Setting | Value | State on 20 December 2026 |
|---|---|---|
| Description | A voice and screen agent for Windows, Telugu first. You talk, it looks, it does. | set |
| Topics | `accessibility`, `computer-use`, `screen-agent`, `telugu`, `voice-assistant`, `windows` | set |
| Website | `https://samrudh2006.github.io/drishti/` | set |
| Social preview | Settings, General, Social preview, Upload an image: `assets/header.png` (2400x640; GitHub crops to 1280x640, so check the mark and the wordmark still sit inside the crop) | **not set** |
| Issues | on, with the templates in `.github/ISSUE_TEMPLATE/` | set |
| Discussions | off; security reports go to `SECURITY.md`, not to a public thread | set |
| Releases | latest is `v0.1.9`; `v0.2.0` is staged in the tree and not published | set |
