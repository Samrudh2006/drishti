# The 45 metrics

Every row is measured against the live repository at github.com/Samrudh2006/drishti,
and each row that depends on a commit names the commit and the date it was read at.
The first pass was measured at 9aef418 on 2026-12-17; rows re-measured since say so
in the cell, so a stale number can be spotted without re-deriving anything. The evidence column names the
command, the file or the run. A row that says **unmeasured** is not a pass: it
means nothing in this box could produce the number, and the reason is given.

Legend: **pass** met, **fail** not met, **part** partly met, **unmeasured** no
number.

## Repo and community

| # | Metric | Score | Evidence |
|---|---|---|---|
| A1 | GitHub community profile health | **pass**, 100% | `GET /community/profile` -> `health_percentage: 100`; files license, readme, contributing, code_of_conduct and pull_request_template all true. `issue_template` still reports false although `.github/ISSUE_TEMPLATE/` holds three files, so GitHub's flag lags the folder |
| A2 | Licence and notice | **pass** | `LICENSE` MIT, API `license.spdx_id: MIT`, `NOTICE` 1831 B, `pyproject.toml` `license = {file = "LICENSE"}`; the release has four assets - the exe, the zip and a `.sha256` beside each - and `LICENSE` and `NOTICE` travel inside the zip at its root (`drishti-windows-x64/LICENSE`, `drishti-windows-x64/NOTICE`), not as release assets. `docs/ATTRIBUTION.md` is in neither the release nor the zip: it lives in the repository |
| A3 | Contribution rules | **pass** | `CONTRIBUTING.md` on main, naming the gate and what a patch has to carry |
| A4 | Issue and PR templates | **pass**, 4 files | `.github/ISSUE_TEMPLATE/bug_report.yml`, `feature_request.yml`, `config.yml` and `.github/PULL_REQUEST_TEMPLATE.md` |
| A5 | Branch protection on main | **fail** | `GET /branches/main` -> `"protected": false`; needs repo admin, so it is reported, not fixed |
| A6 | OpenSSF Scorecard | **part**, 5 of 10, measured | first run 50139184051 at 48663e9 **success**, and `api.securityscorecards.dev/projects/github.com/Samrudh2006/drishti` now serves a score: **5**, read at 2026-12-17T19:35:13Z against 4f4b30d, scorecard v5.7.0. The checks below 5, and whether each is a real gap: `CI-Tests` -1 (no pull request found, not applicable to a one-author repository), `Packaging` -1 (no packaging workflow detected, a real gap), `Code-Review` 0 (0 of 30 approved changesets, inherent to one author), `Maintained` 0 (created within 90 days, resolves with age), `CII-Best-Practices` 0 (no OpenSSF badge, a real gap), `Signed-Releases` 0 (no signatures or provenance, a real gap), `Fuzzing` 0 (not fuzzed, a real gap), `Branch-Protection` 0 (the same fact as A5, needs repo admin), `Pinned-Dependencies` 1 (actions pinned by tag, not SHA, a real gap), `Contributors` 3 (one organisation, inherent), `Security-Policy` 4 (policy file found, partial), `Vulnerabilities` 7 (3 advisories, reconciled in C6) |

## CI and quality gates

| # | Metric | Score | Evidence |
|---|---|---|---|
| B1 | Coverage floor, with an empty-report guard | **pass** | `.github/workflows/ci.yml`: `--cov-fail-under=80` plus a step that fails when `coverage.xml` is missing or `lines-valid < 1000` |
| B2 | Measured coverage | **pass**, 82.52% | on 5a217dd, from the `ci` log of run 50117975875 as read by the release engineer: 14 failed, 5586 passed, 25 skipped in 561.51 s, coverage 82.52 percent against a floor of 80, so the floor is not what failed that run. My own full-suite coverage run does not fit the per-command window here (160 of 323 test files did not finish in 106 s on 1 vCPU), so this number is theirs and is attributed rather than re-derived |
| B3 | mypy strict | **pass**, 0 errors in 222 files | `mypy --strict src/drishti` -> `Success: no issues found in 222 source files` at 96b00bb, where `src/drishti` held 222 `.py` files; it holds 237 at 3ca80b4, and the row is the earlier commit's run |
| B4 | ruff check | **pass** | `ruff check src/drishti tests` -> `All checks passed!` |
| B5 | Latest CI conclusion on main | **part** | the Windows gate is green at 4f4b30d: client-exe run 50139759526 **success**, every step, including "the exe types into Notepad and its click lands where the frame said" and "a control is clicked by its name, and a name that is not there clicks nothing", on a real Windows runner. The `ci` workflow at the same head (50139759351) was still running when this was written, and every earlier `ci` run on main since the fix was cancelled by the next push, so the linux floor and the windows-marked tests have not both finished on one commit yet. Before that, `windows` failed outright at the windows-marked pytest step on 34ec392 and cb73ae4 and three times on 9aef418, and 50117975875 on 5a217dd failed at the linux coverage-floor step with 14 test failures, now fixed |
| B6 | Workflow minutes per push | **part**, 41.8 min | Actions API, median of completed push runs: ci 15.2, windows-session 10.3, windows-engine 9.4, client-exe 4.1, brain-exe 2.3, pages 0.5. CodeQL adds 3.6 min per push (run 50106433233) |
| B7 | ruff format | **fail**, 172 files would be reformatted | `ruff format --check src/drishti tests` at 96b00bb -> `172 files would be reformatted, 371 files already formatted`; nothing in CI checks it |

## Security

| # | Metric | Score | Evidence |
|---|---|---|---|
| C1 | Safety-gate tests | **pass**, 35 test files | `grep -rl safety tests/*.py` at 4f4b30d gives 35 files, up from 31, including `test_capture_gate.py` and `test_capture_gate_characterization.py` |
| C2 | Committed secrets | **pass**, 0 hits | regex scan of all 932 tracked files for `sk-`, `AKIA`, `ghp_`, PEM private keys -> 0 |
| C3 | Fail-closed capture | **pass**, 10 `test_capture_*` files | `tests/test_capture_gate.py`, `test_capture_mask.py`, `test_capture_gate_characterization.py` and seven more at 4f4b30d |
| C4 | Disclosure completeness | **part**, 1 test file | `tests/test_disclosure.py` plus commit 9aef418 "disclosure: every service that receives a screen, a word or a voice"; one file for the whole disclosure surface is thin |
| C5 | SAST and dependency updates | **pass** | `.github/workflows/codeql.yml` scans python and rust in `build-mode: none`; run 50106433233 on 77db09b **success** in 3.6 min. `.github/dependabot.yml` is alerts-only on purpose, because a Dependabot pull request would put a bot on the Contributors page, and `tests/test_dependabot.py` asserts the file. The alerts and malware-alert toggles are repository settings and are not readable from this box without a token |
| C6 | Dependency advisories | **pass**, 0 in what ships, 3 in reference-only code | re-resolved from `pyproject.toml` on 3e3464a at 2026-12-18 00:37 IST with `uv pip compile --python-version 3.12`, then `pip-audit --path`: 41 packages, 0 known vulnerabilities. The OpenSSF Scorecard Vulnerabilities check scores 7 because the repository dependency graph holds 3 advisories; traced them, and they are `zbus_names` 4.3.1 (RUSTSEC-2026-0371), `zvariant` 5.9.2 (RUSTSEC-2026-0370) and `zvariant_derive` 5.9.2 (RUSTSEC-2026-0372) in `clients/Cargo.lock`, which `docs/ENGINE-MAP.md` describes as kept for reference and neither built, imported nor shipped. So the shipped set is clean and the advisory count is real for the tree: the macOS-only pyobjc pins, the Windows-only `uia` extra and the Rust clients are outside the audited set, and the row says so |

## Testing

| # | Metric | Score | Evidence |
|---|---|---|---|
| D1 | Test count | **pass**, 5635 tests in 323 files | `pytest --collect-only -q`, summed per file, at 4f4b30d |
| D2 | Suite runtime | **unmeasured** | single-process run reached 38% in 113 s on 1 vCPU; `-n 8` reached 90% in 105 s; the full number needs more than one command window. The CI `ci` run takes 15.2 min wall including install |
| D3 | Flaky tests | **unmeasured** | needs two full runs of a suite that does not fit one window |
| D4 | Tests that fail when the fix is removed | **unmeasured** | not attempted here; the repo's own convention asks for it in every patch |
| D5 | Platform coverage | **pass** | `pytest.mark.windows` in 3 files and a ci.yml matrix of linux 3.11, linux 3.12, windows-latest, a clean-venv wheel job and a PyInstaller package job. At 4f4b30d the packaged client also ran on a real Windows runner end to end: client-exe run 50139759526, 17 steps green, including typing into Notepad with the click landing where the frame said |

## Docs

| # | Metric | Score | Evidence |
|---|---|---|---|
| E1 | Referenced paths that exist | **pass**, 0 unexplained of 272 | `python3 scripts/ci/doc_refs_check.py` on this tree: 272 references in 59 documents, 0 unexplained. The count moves with every document edited and what the row asserts is the zero, not the number. The two that were unexplained - README.md and docs/MEASURED.md naming .github/workflows/latency.yml before that file existed - closed when the workflow landed, and the checker now runs in ci.yml so a path named in a document and absent from the tree fails a job instead of sitting here |
| E2 | Install path accuracy | **pass** | `install.bat` downloads `releases/latest/download/drishti-windows-x64.zip` and its published `.sha256`, refuses the zip unless the two agree, and unpacks `drishti-client.exe` from it. The release is named by "latest" rather than by a tag, so the path cannot rot when a release is cut. Re-measured 2026-12-18 |
| E3 | Architecture map | **pass** | `docs/ENGINE-MAP.md` exists and its counts come from `scripts/engine_ratio.py`; the `src/vendored` it names is described as replaced and gone, and `src/` has no such directory, so the map is right. The first pass scored this fail because a path-existence check read a historical statement as a claim |
| E4 | Attribution | **pass** | `docs/ATTRIBUTION.md` is in the repository, `NOTICE` and `LICENSE` travel inside the zip at its root, and neither is a release asset (the release carries the exe, the zip and a `.sha256` beside each; see A2) |
| E5 | Changelog | **pass** | `CHANGELOG.md` on main at 3cdb871, written from the commits: 0.1.0's entries and the unreleased work |
| E6 | README claims checked against code | **pass** | the install and capture claims sampled are true, and the `make ci` the documents name now exists (`Makefile` on main at 4019421): `make -n ci` prints the four commands ci.yml runs |

## UX and accessibility

| # | Metric | Score | Evidence |
|---|---|---|---|
| F1 | Contrast against WCAG AA, measured | **pass** | `tests/test_pill_contrast.py` (5 tests, green) asserts AA for text (4.5) and graphics (3.0) with each colour alpha-composited over black, white and mid-grey desktops. Measured on the panel's own ink ground: body text 15.32:1, text_dim 8.92:1, step_pending 6.39:1, idle_text 7.04:1, chip_text 10.68:1, state_live 7.87:1; the error dot at 3.33:1 and the idle waveform at 3.87:1 are graphics and both clear the 3:1 bar; the iris fill at 2.16:1 is decoration inside the mark, not a control. The first pass called this unmeasured because it looked for a hex palette in the docs instead of the theme module |
| F2 | Keyboard reach | **unmeasured** | needs a Windows desktop; the linux suite cannot drive the client |
| F3 | Focus order | **unmeasured** | same |
| F4 | Pill states enumerated | **part** | `docs/PILL.md` lists the states in a table - nine rows of `State`, `Header`, `Voice row`, `Why` - and the whole file has 6 bullet lines, not 37. The code's list is seven phases (`PHASES` in `src/drishti/pill/mark.py`, asserted in `tests/test_pill.py` and walked in `tests/test_documented_claims.py`); Muted and Heard are states the table documents that no phase names, so the nine are still prose rather than data a test walks |
| F5 | Error sentences a person can act on | **unmeasured** | no test asserts that an error string names the next step |

## Performance

| # | Metric | Score | Evidence |
|---|---|---|---|
| G1 | Import time | **pass**, 0.1 ms | `import drishti` timed at 0.1 ms: the heavy modules are imported lazily |
| G2 | Doctor startup | **pass**, 201 ms | `drishti doctor` wall clock, this host, cold interpreter |
| G3 | Memory at rest | **pass**, 10.7 MB | `resource.getrusage().ru_maxrss` after `import drishti` |
| G4 | Capture-to-plan latency | **part**, p50 46.7 ms / p95 78.7 ms | `docs/MEASURED.md`; `scripts/ci/measure_latency.py` in the `latency` workflow, run 50209018274 at `da6dc6c` on windows-latest, 10 samples after two warm-up runs, from the start of the capture to the first command reaching the client. The provider is scripted, so no model inference is in this number: that half still needs a provider key, which a runner must not have |
| G5 | Named bench clocks | **part**, 3 named clocks | `scripts/benchmark_desktop.py` names `request_to_first_fixture_action_ms`, `request_to_terminal_observation_ms`, `first_fixture_action_ms`; the plan's "six clocks" has no list in the tree to check against |

## Release and packaging

| # | Metric | Score | Evidence |
|---|---|---|---|
| H1 | One download that runs by itself | **pass** | the v0.1.3 release carries `Drishti-windows-x64-setup.exe`, one file that installs the client with the frozen brain beside it; `windows-installer` at bc1f3aa installed it silently on a Windows runner, launched the Start menu shortcut, left a client running with no error box and the first-run page answering 200, and uninstalled cleanly. Re-measured 2026-12-18 |
| H2 | Checksum verified by downloading back | **pass** | both v0.1.3 assets were downloaded back from the release and hashed: the installer `e09760fd328c84cf0b530037e5bf5c4b9a995a1fc0e97b122635ed7fdef43acd` at 51,004,292 bytes, the zip `657d916af8ea0a4bd1929ee8a3d0498a149ffc91930fb029e9f6418d69e1e767` at 63,823,282 bytes, each equal to the published `.sha256` beside it. Re-measured 2026-12-18 |
| H3 | Version discipline | **pass** | `pyproject.toml` reads the version from `drishti.__version__`, which is 0.1.3, and the tag is `v0.1.3`: the installer job reads the Add or remove programs entry and the program's own `--version`, both 0.1.3, and refuses a build that disagrees with the tag. The old gap is closed: `install.bat` no longer names a tag at all, it asks for the newest release. Re-measured 2026-12-18 |
| H4 | Rollback story | **pass**, with its limits named | `drishti update rollback` in `src/drishti/update.py` reads the previous entry from the record, refuses when that file is gone, and refuses unless the file's SHA-256 still matches the one recorded when its own download verified. The record is written only after a hash match, so a failed download never becomes the offer. `tests/test_update_characterization.py` is 65 test functions, 94 cases once pytest expands the parametrised ones, and five are named for rollback: `test_a_verified_download_is_recorded_and_rollback_offers_the_one_before`, `test_rollback_with_no_record_refuses_with_its_reason`, `test_rollback_refuses_when_the_recorded_file_is_gone`, `test_rollback_refuses_a_file_that_no_longer_matches_its_record` and `test_the_rollback_sentence_says_what_it_is_doing_and_why_it_is_allowed`. They run against a fake GitHub on 127.0.0.1, so the real HTTP path runs: sockets, redirects, the streaming download and the size cap. The limits, named: none of them is a download from a real published release, none runs on Windows, and nothing installs, because the command prints a path for a person to run. What would make it stronger is one run against the live feed on a Windows machine; the machine-level half, a versioned install with an atomic pointer, is separate work with the installer and does not supersede this record |
| H5 | Published asset matches the tree | **pass** | the v0.1.3 release carries `Drishti-windows-x64-setup.exe` (51,004,292 bytes, sha256 `e09760fd328c84cf0b530037e5bf5c4b9a995a1fc0e97b122635ed7fdef43acd`) and `drishti-windows-x64.zip` (63,823,282 bytes, sha256 `657d916af8ea0a4bd1929ee8a3d0498a149ffc91930fb029e9f6418d69e1e767`). Both were hashed from the build artifacts of tag `v0.1.3` (bc1f3aa), downloaded back from the release and hashed again, and the two agree. Re-measured 2026-12-18 |

## Where they stand

- **pass (30):** A1, A2, A3, A4, B1, B2, B3, B4, C1, C2, C3, C5, C6, D1, D5, E1, E2, E3, E4, E5, E6, F1, G1, G2, G3, H1, H2, H3, H4, H5
- **part (7):** A6, B5, B6, C4, F4, G4, G5
- **fail (2):** A5, B7
- **unmeasured (6):** D2, D3, D4, F2, F3, F5

Forty-five rows: the forty the plan asked for in eight groups of five, plus five
the measurement produced on its own (A6 OpenSSF Scorecard, B6 workflow minutes
per push, B7 ruff format, C6 dependency advisories, E6 README claims).

## What would have to change for the rest to be best

- **B5, the CI light**, is green on the Windows half and still unproven on the
  linux half for one commit: the windows-marked pytest step and the packaged
  client both pass at 4f4b30d, and the `ci` run there needs to finish once without
  being cancelled by the next push for the floor and the two platform jobs to be
  green on the same sha.
- **A5 branch protection** needs repository admin: require the `ci` check on
  `main` and no force pushes.
- **F2, F3 and F5** need a Windows desktop in the loop; they cannot be measured
  from Linux, and a number invented for them would be worse than the gap.
- **B7 and A5 are the last two fails.** B7 waits for an empty queue, because a
  172-file reformat in the middle of tonight's work would collide with everyone.
  A5 is a switch in repository settings: require the `ci` check on `main` and no
  force pushes.
- **D2 to D4** need a runner that will run the suite twice inside one window;
  the CI runner is the right place to publish those three numbers.
