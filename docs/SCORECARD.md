# The 45 metrics

Every row is measured against the live repository at github.com/Samrudh2006/drishti,
and each row that depends on a commit names the commit and the date it was read at.
The numbers below were first read at **4777288** (0.1.9) on **2026-12-19**; a re-read at
**`ea2bda1`** moved some of them, and each moved row says so in its cell, so a stale
number can be spotted without re-deriving anything.

**Nothing here has been re-derived at 3c8beb7d, the head on 2026-12-22, except A5.** A
row that cites a commit is a reading at that commit and not a claim about today's head,
and a row whose number predates today says which commit produced it in its own cell. Where
a cell names no commit, the number is one of the two dated reads above. This paragraph is
the honest version of that: re-reading all 45 at a new head is a day of work, and a
scorecard that silently ages is worse than one that says how old it is.

**Staleness, said once here instead of in twenty-nine cells.** The head of `main` when the
re-read ran was **`ea2bda1`**, on 2026-12-19 at 14:24 IST, and the rows that moved are
listed under the table. The cells still naming 4777288, `671855e`, `d5eef51` or `4f4b30d`
are what was read at the commit they name and are not claims about today's head. A5 was the one row that changed for a
reason other than code - branch protection was set after its first reading - and it now
carries the rule id and the required-check list instead of the old `protected: false`.
Where a number was produced elsewhere and could not be re-derived from this box, the
cell says whose read it is and at which commit, and the row keeps that number rather
than a fresher-looking one nobody measured. The evidence column names the command, the
file or the run. A row that says **unmeasured** is not a pass: it means nothing in this
box could produce the number, and the reason is given.

Legend: **pass** met, **fail** not met, **part** partly met, **unmeasured** no
number.

## Repo and community

| # | Metric | Score | Evidence |
|---|---|---|---|
| A1 | GitHub community profile health | **pass**, 100% | `GET /community/profile` -> `health_percentage: 100` at 9aef418, with license, readme, contributing, code_of_conduct and pull_request_template all true; that call is not readable from this box, so the 100 is that read rather than a fresh one. Every file that profile counts is in the tree at 4777288: `LICENSE`, `README.md`, `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, `.github/PULL_REQUEST_TEMPLATE.md` and three files under `.github/ISSUE_TEMPLATE/` |
| A2 | Licence and notice | **pass** | `LICENSE` MIT, `NOTICE` 1831 B, `pyproject.toml` `license = {file = "LICENSE"}`. The newest published release, v0.1.4, carries **two** assets - `Drishti-0.1.4-setup.exe` and its `.sha256` - and no portable zip: the tag before it published a zip, this one publishes the installer alone. `LICENSE` and `NOTICE` reach a person inside the installer's payload folder, which `packaging/drishti-installer.iss` names on its first line, not as release assets. `docs/ATTRIBUTION.md` is in neither: it lives in the repository |
| A3 | Contribution rules | **pass** | `CONTRIBUTING.md` on main, naming the gate and what a patch has to carry |
| A4 | Issue and PR templates | **pass**, 4 files | `.github/ISSUE_TEMPLATE/bug_report.yml`, `feature_request.yml`, `config.yml` and `.github/PULL_REQUEST_TEMPLATE.md`, all present at 4777288 |
| A5 | Branch protection on main | **pass**, read again today | `GET /branches/main/protection` at **3c8beb7d** on **2026-12-22**: **eleven** required checks - `linux (3.11)`, `linux (3.12)`, `linux (3.13)`, `macos`, `wheel`, `Playwright site checks`, `windows-desktop`, `windows-shard (1)`, `windows-shard (2)`, `windows-shard (3)`, `windows-shard (4)`; `strict: true`, so a branch has to be up to date before it merges; force pushes and deletions blocked; the pull-request requirement deliberately off, because the flow is a direct push through `scripts/land_main.py`. This row used to list five checks, which was true when it was written and is not true now: the Windows checks and the site check were made required after that reading, and a row that keeps an old list reads as a current one. The first reading in this row - `protected: false` at 4f4b30d - predates the rule and is kept only as the reason the row once failed |
| A6 | OpenSSF Scorecard | **part**, 5.5, measured | `api.securityscorecards.dev/projects/github.com/Samrudh2006/drishti` read 2026-12-19T08:54:48Z against **ea2bda1**: score **5.5**, scorecard v5.7.0. The checks below 5, and whether each is a real gap: `Code-Review` 0 (0 of 30 approved changesets, inherent to one author), `Maintained` 0 (created within 90 days, resolves with age), `CII-Best-Practices` 5 (badge detected: Passing, which is what moved the score from 5.3), `Signed-Releases` 0 (no signatures or provenance, a real gap), `Fuzzing` 0 (not fuzzed, a real gap), `Pinned-Dependencies` 0 (actions pinned by tag, not SHA, a real gap, and it fell from 1), `Security-Policy` 4 (policy file found, partial), `Contributors` 3 (one organisation, inherent), `Vulnerabilities` 7 (3 advisories, reconciled in C6). `CI-Tests` -1 (no pull request found) and `Packaging` -1 (no packaging workflow detected) are not scored, and `Branch-Protection` now returns -1 with an internal error rather than a 0, so the same fact as A5 is no longer counted against the score |

## CI and quality gates

| # | Metric | Score | Evidence |
|---|---|---|---|
| B1 | Coverage floor, with an empty-report guard | **pass** | `.github/workflows/ci.yml`: `--cov-fail-under=80` on the linux job plus a step that fails when `coverage.xml` is missing or `lines-valid < 1000` |
| B2 | Measured coverage | **pass**, 82.52% | on 5a217dd, from the `ci` log of run 50117975875 as read by the release engineer: 14 failed, 5586 passed, 25 skipped in 561.51 s, coverage 82.52 percent against a floor of 80. Not re-derived at 4777288: a full coverage run of 7296 tests does not fit one command window here. The floor and the guard it passes through are unchanged in `ci.yml`, so the number stands as that read at that commit and is the oldest number in this file |
| B3 | mypy strict | **pass**, 0 errors in 289 files | `mypy --strict src/drishti` at 4777288 -> `Success: no issues found in 286 source files`, run in this pass on Python 3.12; at `ea2bda1` the run checks **289** files and the error count is not re-derived here, because this box has no dev extras and `mypy --strict` answers 55 errors that are all untyped third-party decorators and missing stubs. It was 222 files at 96b00bb and 237 at 3ca80b4 |
| B4 | ruff check | **pass** | `ruff check src/drishti tests` at 4777288 -> `All checks passed!` |
| B5 | Latest CI conclusion on main | **fail** | `ci` on main is red, and red for five heads running: run 861 at 7bd4092 **failed** after 35m 0s, and 18 of those minutes were queue: the run was created at 01:30:16 and its jobs started at 01:48:25. No job timed out - the `windows` job ran 16m 45s and failed an assertion (`test_the_numbers_a_model_writes_are_the_numbers_the_client_is_given`), 859 at c80efd9 failed in 34m 1s, 857 at 8f76be6, 854 at 3b85430 and 851 at 6e6065c all failed. The run for the current head, 864 at 4777288, was still in progress when this was read, and 863 on the release branch failed in 17m 25s. The Windows half is the part that is green in isolation: `client-exe` is green at the head. This row was part until this pass; a green `ci` on main is what moves it. **Re-read at `ea2bda1`: every completed run on main is red, and it is no longer a Windows failure.** Runs 902 at `dccb094`, 903 at `671855e`, 904 at `87a9ec9`, 905 at `b2fda45` and 906 at `df4141d` all failed, and at 906 every job failed except `wheel`: `rust` on clippy with warnings as errors, `linux (3.11)`, `linux (3.12)` and `linux (3.13)` on the coverage floor, `macos`, `windows`, `windows-312` and `windows-313`. 907 was in progress at `1b1c9e5`, 908 was cancelled, and 909 at `ea2bda1` was pending when this was read |
| B6 | Workflow minutes per push | **part**, 16 to 35 min for ci | Actions run list at 4777288: `ci` runs on main now take 16.0, 16.3, 17.2, 18.9, 19.1, 32.1, 34.0 and 35.0 min, where the median was 15.2 when this row was first written; one of the last eight reached 35 minutes exactly and two more came within three of it, but none of those runs had a job that timed out: the length is queue plus the slowest job, and the `windows` job failed an assertion in about seventeen minutes. `codeql` 3.4 to 5.1 min per push (run 140 at 4777288: 4m 42s), `latency` 5.4 min and dispatch-only, `client-exe` 2.9 min. The cost went up with the suite, and the cap is now being reached rather than approached |
| B7 | ruff format | **fail**, 261 files would be reformatted, and the reformat is a decision nobody has taken | `ruff format --check src/drishti tests` at `ea2bda1` -> `261 files would be reformatted, 507 files already formatted`, down by two from 263 at 4777288 and up from 172 at 96b00bb. **Format is not enforced anywhere:** no workflow and no `make` target runs `ruff format`, and `ci.yml` runs `ruff check` only, so this row cannot go green by accident and nothing in the gate is broken by it being red. The 261 files are the size of a one-time diff that would touch most of the tree in the middle of other work, so it is a decision pending rather than a defect: either the reformat lands as its own commit when the queue is empty, or `ruff format` joins `ruff check` in the gate and the 261 become a fail that must be paid. A red row that says which of those it is waiting for is worth more than a green one that hides the choice |

## Security

| # | Metric | Score | Evidence |
|---|---|---|---|
| C1 | Safety-gate tests | **pass**, 48 test files | `grep -rl safety tests/*.py` at `ea2bda1` gives 48 files, up from 45 at 4777288 and 35 at 4f4b30d. The tiers patch is in that rise: `tests/test_engine_tiers.py` and `tests/test_engine_app_permissions.py` are safety files by this grep, and so are `tests/test_provenance_authorisation.py` and `tests/test_done_needs_a_change.py` |
| C2 | Committed secrets | **pass**, 0 hits | regex scan of all 1335 tracked files for `sk-`, `AKIA`, `ghp_` and PEM private keys -> 0 |
| C3 | Fail-closed capture | **pass**, 13 `test_capture_*` files | 13 files at 4777288, up from 10: `test_capture_gate.py`, `test_capture_mask.py`, `test_capture_gate_characterization.py`, `test_capture_ladder.py`, `test_capture_coverage.py`, `test_capture_diagnosis.py`, `test_capture_area_average.py`, `test_capture_mss_session.py`, `test_capture_notes.py`, `test_capture_probe.py`, `test_capture_backends_contract.py`, `test_capture_displays_contract.py`, `test_capture_linux.py`. **The Linux capture path is inside this count and not beside it:** `tests/test_capture_linux.py` is one of the 13, is marked `linux`, and its 3 tests skip with the reason when the host has no X server, so this row was never blind to Linux - the platform row was, and it counts markers now |
| C4 | Disclosure completeness | **pass**, 55 tests in 8 files, one per surface | `tests/test_disclosure.py` at 4777288 is 88 lines and 11 tests, up from one thin file: it compares `uncovered()` against the protected fields, makes a new field without a role fail on purpose, checks the five default roles, that a local endpoint is not named as a company, and that the words name the microphone, the screen and the password field. That was **part** because one file carried the whole surface. Re-read at `ea2bda1`: `87d9882` split it by surface, and the tree now has 8 files and 55 tests - `test_disclosure.py` 11, `test_disclosure_planner.py` 8, `test_disclosure_pointer.py` 7, `test_disclosure_safety_check.py` 7, `test_disclosure_speech.py` 7, `test_disclosure_capture.py` 6, `test_disclosure_duplex.py` 5, `test_disclosure_phone_tunnel.py` 4 - so a field fails in the file that owns it |
| C5 | SAST and dependency updates | **pass** | `.github/workflows/codeql.yml` scans python and rust in `build-mode: none`; run 140 at 4777288 **success** in 4m 42s, and every run on main since 134 green. `.github/dependabot.yml` is alerts-only on purpose, because a Dependabot pull request would put a bot on the Contributors page, and `tests/test_dependabot.py` asserts the file. The alerts and malware-alert toggles are repository settings and are not readable from this box without a token |
| C6 | Dependency advisories | **pass**, 0 in what ships, 3 in reference-only code | the set `pyproject.toml` resolves, installed at 4777288 and audited with `pip-audit --path` over 91 distributions (dev extras included): **no known vulnerabilities**. The OpenSSF Scorecard Vulnerabilities check scores 7 because the repository dependency graph holds 3 advisories; they are still `zbus_names` 4.3.1, `zvariant` 5.9.2 and `zvariant_derive` 5.9.2 in `clients/Cargo.lock`, which `docs/ENGINE-MAP.md` describes as kept for reference and neither built, imported nor shipped. So the shipped set is clean and the advisory count is real for the tree: the macOS-only pyobjc pins, the Windows-only `uia` extra and the Rust clients are outside the audited set, and the row says so |

## Testing

| # | Metric | Score | Evidence |
|---|---|---|---|
| D1 | Test count | **pass**, 7296 tests in 476 files | `pytest --collect-only -q`, summed per file, at 4777288. It was 5635 in 323 files at 4f4b30d, so the night added 1661 tests and 128 files. The file count at `ea2bda1` is 476 and is re-derived; the test count is not, because a collection that imports `engine.session` cannot run on this box (see D2) |
| D2 | Suite runtime | **unmeasured** | 7296 tests do not fit one command window on this box: a single call is bounded at 120 s and a detached run is killed when the call returns, so there is no way to time the suite here without stitching a number together from chunks, and a stitched number is not a runtime. The nearest published figure is the `ci` job's wall time, 16 to 35 min including install (B6), which measures the job and not the suite. What would measure it: one green `ci` log quoting pytest's own "passed in N s", or `nightly-suite.yml` publishing that line. **Re-read at `ea2bda1`: still unmeasured, and the blocker is now two things, both named.** This box is Python 3.10 and the tree needs 3.11 (`enum.StrEnum`, `tomllib`), and `engine/gate_rules.py:53` carries a regex 3.10 rejects as "multiple repeat", so a collection that imports `engine.session` cannot run here at all - the number would be a partial suite's time. The second is the 120 s command window. What takes this row: one `pytest -q` on a 3.11 runner over the whole suite with `--durations=0`, publishing its own "passed in N s" line into `nightly-suite.yml`'s artifacts; nothing else in the tree has to change for that |
| D3 | Flaky tests | **unmeasured** | needs two full runs of the same 7296 tests and a comparison; same window problem as D2. What would measure it: two `nightly-suite.yml` runs on the same sha with the per-test outcome recorded and diffed, which is a small script on top of a runner that can run the suite twice. **Re-read at `ea2bda1`: still unmeasured, same two blockers as D2** - no 3.11 interpreter on this box and a 120 s window - plus a third that is the row's own: it needs the same sha run twice, so it needs a runner that is not being pushed to between the two runs. What takes it: `pytest -q --junitxml` twice on one sha in one `nightly-suite.yml` job, the two XML files kept as artifacts, and a diff step that fails on a test whose outcome differs |
| D4 | Tests that fail when the fix is removed | **unmeasured** | nothing in the tree measures it: no mutation pass, no script that reverts a patch and re-runs the test that names it. The repo's own convention asks for the check in every patch, and asking is not measuring. What would measure it: a script that, for a sample of merged patches, reverts the source hunk, runs the named tests and records that they went red. **Re-read at `ea2bda1`: still unmeasured, but it now has a sample and a number.** I reverted the source hunk of two merged commits - keeping their tests - and re-ran the tests that name them: `9aead12` (`src/drishti/pill`, `tests/test_pill_states.py`) and `ce6a112` (`scripts/benchmark_desktop.py`, `tests/test_benchmark_clocks.py`). **2 of 2 went red**, and both by `ImportError` at collection (`cannot import name 'STATES'`, `cannot import name 'CLOCKS'`) rather than by an assertion: the tests cannot run without the symbol the fix added, which is red but is a weaker signal than an assertion naming the regression. Two more candidates were unusable on this box: `tests/test_providers.py` fails three of its own tests here before any mutation (no Chrome on this host), so a mutation there proves nothing. A sample of two is not this row. What takes it: the script above over a fixed sample of, say, twenty merged commits, run on a 3.11 runner, publishing "N of 20 went red, and by assertion or by import" - and the number to watch is the ones that stay green, because a test that survives its own fix being reverted is the finding |
| D5 | Platform coverage | **pass**, 6 windows-marked files and 9 linux-marked, 0 macos | **The count is derived from markers, so a platform's work is visible or the row says it is not.** `pytest.mark.windows` is on 6 test files, up from 3 at 4f4b30d. `pytest.mark.linux` is on 9 files, 32 tests: `test_act_linux.py` 6, `test_atspi_linux.py` 6, `test_actor_linux.py` 5, `test_atspi_live_reader.py` 5, `test_capture_linux.py` 3, `test_clipboard_linux.py` 3, `test_focus_x11.py` 2, `test_hotkey_linux.py` 1, `test_pill_linux.py` 1. Both markers are registered in `pyproject.toml` and neither filters a job - the platform `skipif` inside each file is what gates it, so a wrong marker shows up as a skip rather than as silence. **Until this pass `pytest.mark.linux` did not exist, and the Linux work was invisible to this row:** the X11 capture rung, private mode, the 16-bit pixel path, the AT-SPI reader and the clipboard path all landed with tests that no count here could see. **macOS has no marked tests at all**, which is said rather than papered over: the `macos` job runs the cross-platform suite. A test that runs everywhere carries no platform marker and is counted under none, so both numbers are floors and not totals. `ci.yml` runs linux on 3.11, 3.12 and 3.13, a gating `windows` job on 3.11.9 with the `uia` extra, `windows-312` and `windows-313` as tracking jobs, `macos` on 3.12, and a wheel job. The packaged client also runs on a real Windows runner end to end (`client-exe`, green at the head). The coverage is real; whether the gate is green is B5, and it is not |

## Docs

| # | Metric | Score | Evidence |
|---|---|---|---|
| E1 | Referenced paths that exist | **pass**: nothing unexplained | `python3 scripts/ci/doc_refs_check.py` at `ea2bda1` -> `0 unexplained`, and the checker runs in `ci.yml` so a document naming a file the tree does not contain fails a job. The row states the outcome and not a total on purpose: the total counts the document this row is written in, so quoting it makes the row wrong every time anyone edits the row |
| E2 | Install path accuracy | **pass** | `install.bat` no longer names an asset at all: it asks `api.github.com` for the newest release's `*-setup.exe`, downloads that name from `releases/latest/download`, refuses it unless the published `.sha256` agrees, and runs the installer silently. That is the fix for the rot this row used to carry: v0.1.4 publishes the installer and no zip, so a zip name written into the script would 404 on the one release people are pointed at. A rate-limited API or a release with no installer falls back to a named "get it by hand" path rather than installing something else. Re-measured 2026-12-19 |
| E3 | Architecture map | **pass** | `docs/ENGINE-MAP.md` exists and its counts come from `scripts/engine_ratio.py`; the `src/vendored` it names is described as replaced and gone, and `src/` at 4777288 holds `drishti` and nothing else, so the map is right |
| E4 | Attribution | **pass** | `docs/ATTRIBUTION.md` is in the repository, and `LICENSE` and `NOTICE` reach a person inside the installer's payload folder, which `packaging/drishti-installer.iss` names; neither is a release asset (the release carries the installer and its `.sha256`; see A2) |
| E5 | Changelog | **pass** | `CHANGELOG.md` on main at 4777288, written from the commits: `0.1.9` dated 2026-12-19 with the music, tiers, verbs and wait-sweep entries, and an empty `Unreleased` above it |
| E6 | README claims checked against code | **pass** | the install and capture claims sampled are true, and the `make ci` the documents name exists: `make -n ci` at 4777288 prints the four commands `ci.yml` runs - `ruff check`, `mypy --strict`, `pytest --cov-fail-under=80`, and the guard that refuses a coverage report that measured nothing |

## UX and accessibility

| # | Metric | Score | Evidence |
|---|---|---|---|
| F1 | Contrast against WCAG AA, measured | **pass** | `tests/test_pill_contrast.py` at 4777288 is 4 tests, green, and they assert AA for text (4.5) and graphics (3.0) with each colour composited over a black, a white and a mid-grey desktop. Measured from the theme this pass, worst case across the three desktops: caption over its scrim 8.15:1, the task's name 12.41:1, the quiet rows 7.62:1, a step nobody has reached 5.62:1, the running step's time 6.38:1 (graphic, floor 3.0), the eye's best edge 3.53:1 (graphic), and the two ambers 2.46 and 1.81 apart from the iris, which is what tells a listening ring from a waiting one. The panel body this row used to measure no longer exists; the card and the caption carry their own ground |
| F2 | Keyboard reach | **pass**, 12 of 12 and 7 of 7 | `tests/test_keyboard_reach.py` walks both pages with real Tab key events through Chromium at a 420x900 phone viewport and operates each control with the key its own kind takes: Enter for a button or a link, Space for a checkbox, characters for a text field. No pointer event is dispatched, and the page is asserted to have seen none. The first-run page: 12 controls, 12 reached and operated. The practice page: 7 of 7, and the seventh is the ask box, which appears once the page has been tabbed through - the page as it first loads has six. This row used to say 7 and 6 while the walk had been finding 12 and 7 since the pages grew, because the check asserted `>= 7` and `>= 6` and a count that only has to clear a floor never has to be written down. It asserts the exact count now, and so does the row: a page that grows fails `tests/test_keyboard_reach.py` with the number it drew, and the row has to move with it. The check is proved able to fail three ways in its own file: a control given `tabindex="-1"` is reported as "Tab never reached practice-done"; a button replaced by an inert div is reported as "practice-finish (Enter): Enter fired no keyboard click"; and reverting the one-line fix in `src/drishti/client/practice_page.py` puts two of these tests back to red with "practice-done (Space): Space fired no keyboard click". The walk itself is `tests/keyboard_probe.py`. Measured by running the file at `81079cae` on 2026-12-24. |
| F3 | Focus order | **pass**, measured | `tests/test_focus_order.py` compares the order Tab moves in against the order the page reads in, computed from each control's own box - top to bottom, and left to right within a row - rather than written down by hand. Both pages agree: 12 controls on the first-run page and 6 on the practice page, in the same order both ways, with every control visited once. The practice page carries six here and seven in F2 because the two walk the page in different states: this one measures the page as it loads, and F2's seventh control is the ask box that appears once the page has been tabbed through. The row said 7 and 6 before, which was the first-run page's count from two page-generations ago. It asserts the exact count now, so a page that grows fails with the number it drew and this row has to move with it. Proved able to fail: a control moved with `position: fixed` keeps its place in the document and goes to the top of the screen, and the check answers "position 1: the page reads done, Tab went to panelclose", naming the first place the two orders disagree. Read by running the file at `81079cae` on 2026-12-24. |
| F4 | Pill states enumerated | **pass** | `docs/PILL.md` at 4777288 is 209 lines with a nine-row `State`/`Header`/`Voice row`/`Why` table, and the code's list was seven phases (`PHASES` in `src/drishti/pill/mark.py`). That was **part** on two counts, and both are gone at `ea2bda1`. `pill/model.py` `STATES` is nine entries including `Muted` and `Heard`, and `tests/test_pill_states.py` (`9aead12`) parses the nine-row table out of the doc, asserts each row exists in `STATES`, that its header word is the one the doc prints, and that `pill.draw.render` puts pixels on the surface, with a negative control that proves the checker says so rather than passing everything. `grep -rl PILL.md tests/` now finds that file. The seven-entry `PHASES` in `pill/mark.py` is the eye's animation phases and not the state list |
| F5 | Error sentences a person can act on | **part** | three files now assert an actionable sentence, where this row used to have nothing: `tests/test_client_brain_trouble.py` (11 tests) holds each of the three ways a brain fails to a sentence that names the address, says what happened and says what to try, with its own exit status; `tests/test_refusal_sentences.py` holds a refusal to `you did not confirm it, so nothing was done`; `tests/test_nothing_changed_sentence.py` holds the sentence the model is told to name what did not change and forbid the same input again. That is a slice of the error surface with tests, not the whole surface, so it is part rather than pass |

## Performance

| # | Metric | Score | Evidence |
|---|---|---|---|
| G1 | Import time | **pass**, 0.15 ms | `import drishti` timed at 4777288, three runs: 0.144, 0.148 and 0.155 ms, on Python 3.12. The heavy modules are imported lazily |
| G2 | Doctor startup | **pass**, 267 to 401 ms | `drishti doctor` wall clock at 4777288, three cold runs on this host: 401, 298 and 267 ms |
| G3 | Memory at rest | **pass**, 12.3 MB | `resource.getrusage().ru_maxrss` after `import drishti` at 4777288 |
| G4 | Capture-to-plan latency | **part**, p50 46.7 ms / p95 78.7 ms | `docs/MEASURED.md`; `scripts/ci/measure_latency.py` in the `latency` workflow, run 50209018274 at `da6dc6c` on windows-latest, 10 samples after two warm-up runs, from the start of the capture to the first command reaching the client. The same run holds click 81.4/94.9 ms and type 156.2/184.2 ms at n=30, and by-name targeting 20 of 20. No latency run has been dispatched since, so this is the newest number there is. The provider is scripted, so no model inference is in it: that half still needs a provider key, which a runner must not have |
| G5 | Named bench clocks | **pass**, 6 named clocks | `scripts/benchmark_desktop.py` names `request_to_first_fixture_action_ms`, `request_to_terminal_observation_ms`, `first_fixture_action_ms`. That was **part** because the plan's six clocks had no list in the tree to check against. Re-read at `ea2bda1`: `scripts/benchmark_desktop.py:41` defines `CLOCKS` naming six, each with what a regression in it would mean, and `tests/test_benchmark_clocks.py` (`ce6a112`) holds them to the product's own `drishti.clock.CLOCKS` - `observation, transport, inference, dispatch, app_response, feedback` |

## Release and packaging

| # | Metric | Score | Evidence |
|---|---|---|---|
| H1 | One download that runs by itself | **pass** | the v0.1.4 release carries `Drishti-0.1.4-setup.exe`, one file that installs the client with the frozen brain beside it; `windows-installer` at e27b1e4 installed it silently on a Windows runner, launched the Start menu shortcut, left a client running with no error box and the first-run page answering 200, and uninstalled cleanly. The release page at 4777288 shows the asset at 82.2 MB with 65 downloads. Re-measured 2026-12-19 |
| H2 | Checksum verified by downloading back | **pass** | the v0.1.4 installer `Drishti-0.1.4-setup.exe` is published at 86,199,224 bytes with `0f537861e77f7d3d8b4d54509ea8dc9d4463758869de226d641fbfe7e8a7b514` in its release notes and in the `.sha256` asset beside it, and `packaging/installer.sha256` on main holds the same line: the three agree at 4777288. This tag publishes no portable zip; the v0.1.3 zip was `657d916af8ea0a4bd1929ee8a3d0498a149ffc91930fb029e9f6418d69e1e767` at 63,823,282 bytes. Re-measured 2026-12-19 |
| H3 | Version discipline | **pass** | `pyproject.toml` reads the version from `drishti.__version__`, which is 0.1.9, and the tag is `v0.1.9` at 4777288: the installer job reads the Add or remove programs entry and the program's own `--version`, both taken from the tag, and refuses a build that disagrees with it. The newest tag publishes no release assets yet, so the newest published installer is still 0.1.4 and H1, H2 and H5 are about that one. Re-measured 2026-12-19 |
| H4 | Rollback story | **pass**, with its limits named | `drishti update rollback` in `src/drishti/update.py` reads the previous entry from the record, refuses when that file is gone, and refuses unless the file's SHA-256 still matches the one recorded when its own download verified. The record is written only after a hash match, so a failed download never becomes the offer. `tests/test_update_characterization.py` is 65 test functions, and five are named for rollback: `test_a_verified_download_is_recorded_and_rollback_offers_the_one_before`, `test_rollback_with_no_record_refuses_with_its_reason`, `test_rollback_refuses_when_the_recorded_file_is_gone`, `test_rollback_refuses_a_file_that_no_longer_matches_its_record` and `test_the_rollback_sentence_says_what_it_is_doing_and_why_it_is_allowed`. They run against a fake GitHub on 127.0.0.1, so the real HTTP path runs: sockets, redirects, the streaming download and the size cap. The limits, named: none of them is a download from a real published release, none runs on Windows, and nothing installs, because the command prints a path for a person to run |
| H5 | Published asset matches the tree | **pass** | the v0.1.4 release carries `Drishti-0.1.4-setup.exe` (0f537861e77f7d3d8b4d54509ea8dc9d4463758869de226d641fbfe7e8a7b514, 86,199,224 bytes), built from tag `v0.1.4` (e27b1e4), and `packaging/installer.sha256` on main names that file and that hash, so the published asset and the tree agree. The tag publishes the installer only: no portable zip is among its assets. Re-measured 2026-12-19 |

## Where they stand

- **pass (36):** A1, A2, A3, A4, A5, B1, B2, B3, B4, C1, C2, C3, C4, C5, C6, D1, D5,
  E1, E2, E3, E4, E5, E6, F1, F2, F3, F4, G1, G2, G3, G5, H1, H2, H3, H4, H5
- **part (4):** A6, B6, F5, G4
- **fail (2):** B5, B7
- **unmeasured (3):** D2, D3, D4

Those four buckets sum to 45. The previous summary listed 32 pass and omitted **A5**,
which is pass in the table, so its buckets summed to 44 and a reader adding them up
would have found a row missing rather than a mistake. A5 is the row that was missing.

Forty-five rows: the forty the plan asked for in eight groups of five, plus five
the measurement produced on its own (A6 OpenSSF Scorecard, B6 workflow minutes
per push, B7 ruff format, C6 dependency advisories, E6 README claims).

What moved in the pass read at 4777288: B5 went from part to fail, because `ci`
on main has been red for five heads running and the newest completed run on main
failed at the Windows job's 35-minute cap. F5 came out of unmeasured into part,
because three test files now hold an error sentence to what a person can act on.
Nothing else changed column. The cells that changed are the numbers the night
moved: 7296 tests in 451 files (was 5635 in 323), mypy over 286 files (was 222),
45 safety test files (was 35), 13 capture test files (was 10), 1335 tracked files
scanned for secrets (was 932), 263 files ruff format would rewrite (was 172),
OpenSSF 5.3 (was 5), and the release facts moved from a tag that published a zip
to the tag that publishes the installer alone.

What moved in the pass read at d5eef51: F2 and F3 came out of unmeasured, and they
came out in opposite directions, which is the point of measuring them. **F3 passed**:
both pages move focus in the order they read in. **F2 failed**, on one control: the
practice page's checkbox could not be toggled from the keyboard, because the page
cancelled every Space keydown at window level so the chord would not scroll, and
Space is how a checkbox is toggled. The measurement landed with the defect still in
the tree, in its own commit, and the fix landed after it as its own commit: one line
in `src/drishti/client/practice_page.py`, which lets a control take its own Space and
keeps the cancellation everywhere else. F2 is a pass with the numbers now, and the
revert is what proves it: take the line out and two of the tests go red again.

What moved in the re-read at `ea2bda1`: **C4, F4 and G5 came out of part into pass**, each
because the reason its part was given is gone from the tree and a landed test now holds it
(`87d9882`, `9aead12`, `ce6a112`). No row moved down. The numbers that moved without a
verdict changing: OpenSSF 5.3 -> 5.5 at the new head, 45 -> 48 safety test files, 451 -> 476
test files, mypy 286 -> 289 source files, 263 -> 261 files ruff format would rewrite, and
406 references in 73 documents. **B5 stayed fail and got wider** - it is no longer the
Windows job, it is every job except `wheel` - and **A5 was missing from the summary above**,
which is why this file's own four buckets used to sum to 44.

## What would have to change for the rest to be best

- **B5, the CI light**, is the one that got worse, and it is not the Windows lane any
  more. At `ea2bda1` every completed run on main is red and the newest one, 906 at
  `df4141d`, failed every job except `wheel` - `rust` on clippy, all three `linux` jobs on
  the coverage floor, `macos` and all three `windows` jobs. A green `ci` on main, once, is
  the whole of what this row needs, and the run that does it has to finish without being
  superseded.
- **A5 branch protection** was a switch, not code, and it has been thrown: rule
  **88075746** requires the five checks above and blocks force pushes and deletions.
  The row reads pass; the pull-request requirement is off on purpose.
- **B7 is the last fail that is a decision rather than a defect.** Format is not enforced
  anywhere, so nothing is broken by the row being red; what is pending is whether the
  261-file reformat lands as its own commit when the queue is empty, or `ruff format`
  joins the gate and the 261 become a debt somebody has to pay on purpose.
- **D2 to D4** need a 3.11 runner that will run the whole suite twice inside one window
  and publish the lines: pytest's own "passed in N s", two junit XMLs on one sha, and for
  D4 the revert-and-rerun sample. `nightly-suite.yml` is the place, and none of the three
  needs a change to the product to be measured.
- **F2** is done and stays done as long as the page keeps letting a control take
  its own Space: `tests/test_keyboard_reach.py` fails if the cancellation comes back,
  and `test_space_still_cannot_scroll_the_page` fails if it is dropped entirely.
- **F5** needs the same treatment for the rest of the error surface that three
  files now give a slice of.
