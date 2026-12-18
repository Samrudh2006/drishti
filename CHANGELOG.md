# Changelog

Newest first. Versions follow the tags in this repository.

## Unreleased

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
  command, file, URL or run id behind it, and eleven rows marked unmeasured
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
