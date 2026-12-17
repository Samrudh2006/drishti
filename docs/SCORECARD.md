# The 40 metrics

Every row is measured against main at 96b00bb (2026-12-17, 22:37 IST) and the
live repository at github.com/Samrudh2006/drishti. The first pass was measured at
9aef418; several rows have moved since because the fixes landed on main in
between, and they are marked as re-measured. The evidence column names the
command, the file or the run. A row that says **unmeasured** is not a pass: it
means nothing in this box could produce the number, and the reason is given.

Legend: **pass** met, **fail** not met, **part** partly met, **unmeasured** no
number.

## Repo and community

| # | Metric | Score | Evidence |
|---|---|---|---|
| A1 | GitHub community profile health | **pass**, 100% | `GET /community/profile` -> `health_percentage: 100`; files license, readme, contributing, code_of_conduct and pull_request_template all true. `issue_template` still reports false although `.github/ISSUE_TEMPLATE/` holds three files, so GitHub's flag lags the folder |
| A2 | Licence and notice | **pass** | `LICENSE` MIT, API `license.spdx_id: MIT`, `NOTICE` 1831 B, `pyproject.toml` `license = {file = "LICENSE"}`; the release carries both as assets |
| A3 | Contribution rules | **pass** | `CONTRIBUTING.md` on main, naming the gate and what a patch has to carry |
| A4 | Issue and PR templates | **pass**, 4 files | `.github/ISSUE_TEMPLATE/bug_report.yml`, `feature_request.yml`, `config.yml` and `.github/PULL_REQUEST_TEMPLATE.md` |
| A5 | Branch protection on main | **fail** | `GET /branches/main` -> `"protected": false`; needs repo admin, so it is reported, not fixed |
| A6 | OpenSSF Scorecard | **unmeasured** | `GET api.securityscorecards.dev/projects/github.com/Samrudh2006/drishti` -> 404; the project has no published scorecard run yet |

## CI and quality gates

| # | Metric | Score | Evidence |
|---|---|---|---|
| B1 | Coverage floor, with an empty-report guard | **pass** | `.github/workflows/ci.yml`: `--cov-fail-under=80` plus a step that fails when `coverage.xml` is missing or `lines-valid < 1000` |
| B2 | Measured coverage | **part**, floor met at 226e1b7 | linux (3.11) and linux (3.12) both **success** on run 50068152416; the exact percentage is not readable without an authenticated log download (`/logs` -> 403) and the full suite does not fit the 110 s per-command window on a 1-vCPU box |
| B3 | mypy strict | **pass**, 0 errors in 222 files | `mypy --strict src/drishti` -> `Success: no issues found in 222 source files` at 96b00bb |
| B4 | ruff check | **pass** | `ruff check src/drishti tests` -> `All checks passed!` |
| B5 | Latest CI conclusion on main | **part** | re-measured at 96b00bb: the six-run red streak is over. Run 50106433455 on 77db09b: `linux (3.11)` success, `wheel` success, `linux (3.12)` and `windows` **cancelled** by the next push rather than failed. `ci` on 96b00bb was still pending when this was measured, so no completed green `ci` exists yet on a post-fix commit |
| B6 | Workflow minutes per push | **part**, 41.8 min | Actions API, median of completed push runs: ci 15.2, windows-session 10.3, windows-engine 9.4, client-exe 4.1, brain-exe 2.3, pages 0.5. CodeQL adds 3.6 min per push (run 50106433233) |
| B7 | ruff format | **fail**, 172 files would be reformatted | `ruff format --check src/drishti tests` at 96b00bb -> `172 files would be reformatted, 371 files already formatted`; nothing in CI checks it |

## Security

| # | Metric | Score | Evidence |
|---|---|---|---|
| C1 | Safety-gate tests | **pass**, 31 test files | `grep -rl safety tests/*.py` -> 31 files, including `test_capture_gate.py` and `test_capture_gate_characterization.py` |
| C2 | Committed secrets | **pass**, 0 hits | regex scan of all 932 tracked files for `sk-`, `AKIA`, `ghp_`, PEM private keys -> 0 |
| C3 | Fail-closed capture | **pass**, 8 `test_capture_*` files | `tests/test_capture_gate.py`, `test_capture_mask.py`, `test_capture_gate_characterization.py` and five more |
| C4 | Disclosure completeness | **part**, 1 test file | `tests/test_disclosure.py` plus commit 9aef418 "disclosure: every service that receives a screen, a word or a voice"; one file for the whole disclosure surface is thin |
| C5 | SAST and dependency updates | **pass** | `.github/workflows/codeql.yml` scans python and rust in `build-mode: none`; run 50106433233 on 77db09b **success** in 3.6 min. `.github/dependabot.yml` is alerts-only on purpose, because a Dependabot pull request would put a bot on the Contributors page, and `tests/test_dependabot.py` asserts the file. The alerts and malware-alert toggles are repository settings and are not readable from this box without a token |
| C6 | Dependency advisories | **unmeasured** | the advisory APIs need an authenticated token; no `pip-audit` result exists in the tree |

## Testing

| # | Metric | Score | Evidence |
|---|---|---|---|
| D1 | Test count | **pass**, 5572 tests in 320 files | `pytest --collect-only -q`, summed per file, at 96b00bb |
| D2 | Suite runtime | **unmeasured** | single-process run reached 38% in 113 s on 1 vCPU; `-n 8` reached 90% in 105 s; the full number needs more than one command window. The CI `ci` run takes 15.2 min wall including install |
| D3 | Flaky tests | **unmeasured** | needs two full runs of a suite that does not fit one window |
| D4 | Tests that fail when the fix is removed | **unmeasured** | not attempted here; the repo's own convention asks for it in every patch |
| D5 | Platform coverage | **pass** | `pytest.mark.windows` in 3 files; ci.yml matrix: linux 3.11, linux 3.12, windows-latest, a clean-venv wheel job, and a PyInstaller package job |

## Docs

| # | Metric | Score | Evidence |
|---|---|---|---|
| E1 | Referenced paths that exist | **fail**, 156 of 180 (24 dangling) | every backticked path and markdown link in 46 `.md` files checked against the tree at 96b00bb; examples: `protocol/README.md` -> `tests/test_protocol_spec.py`, `docs/README.md` -> `docs/favicon-snippet.html`, `docs/ENGINE-MAP.md` -> `src/vendored` |
| E2 | Install path accuracy | **pass** | `install.bat:51` fetches `releases/download/v0.1.0/drishti-client.exe`; the asset exists and downloading it back gives `5a14ee18...`, equal to `packaging/client.sha256` |
| E3 | Architecture map | **fail** | `docs/ENGINE-MAP.md` and `docs/REWRITE.md` describe `src/vendored/`, which is not in the tree |
| E4 | Attribution | **pass** | `docs/ATTRIBUTION.md`, `NOTICE`, and both shipped as release assets |
| E5 | Changelog | **fail**, 0 files | no `CHANGELOG.md`; the release note for v0.1.0 is the only record |
| E6 | README claims checked against code | **part** | the install and capture claims sampled are true; the `make ci` claim was not, because there was no Makefile |

## UX and accessibility

| # | Metric | Score | Evidence |
|---|---|---|---|
| F1 | Contrast against WCAG AA, measured | **unmeasured** | no contrast check in the tree and no hex palette in `docs/BRAND.md` to measure from; the colours live in `docs/_brand/*.html` |
| F2 | Keyboard reach | **unmeasured** | needs a Windows desktop; the linux suite cannot drive the client |
| F3 | Focus order | **unmeasured** | same |
| F4 | Pill states enumerated | **part** | `docs/PILL.md` describes the states in prose (37 bullet lines) but nothing lists them as data a test can walk |
| F5 | Error sentences a person can act on | **unmeasured** | no test asserts that an error string names the next step |

## Performance

| # | Metric | Score | Evidence |
|---|---|---|---|
| G1 | Import time | **pass**, 0.1 ms | `import drishti` timed at 0.1 ms: the heavy modules are imported lazily |
| G2 | Doctor startup | **pass**, 201 ms | `drishti doctor` wall clock, this host, cold interpreter |
| G3 | Memory at rest | **pass**, 10.7 MB | `resource.getrusage().ru_maxrss` after `import drishti` |
| G4 | Capture-to-plan latency | **unmeasured** | needs a Windows desktop and a provider key; `bench_live.py` is excluded from the suite on purpose |
| G5 | Named bench clocks | **part**, 3 named clocks | `scripts/benchmark_desktop.py` names `request_to_first_fixture_action_ms`, `request_to_terminal_observation_ms`, `first_fixture_action_ms`; the plan's "six clocks" has no list in the tree to check against |

## Release and packaging

| # | Metric | Score | Evidence |
|---|---|---|---|
| H1 | One download that runs by itself | **part** | `.github/workflows/windows-zip.yml` builds the client with the frozen brain beside it, zips it, hashes it and keeps it as an artifact; it deliberately does not publish, so the live release still serves the earlier build |
| H2 | Checksum verified by downloading back | **pass** | asset downloaded back: `5a14ee18684c6a4f3148de0907ec0473e567db446bbe9b68222822d4383dfc72`, identical to `packaging/client.sha256` |
| H3 | Version discipline | **pass** | `pyproject.toml` 0.1.0 = `src/drishti/__init__.py` 0.1.0 = tag `v0.1.0` = the URL in `install.bat` |
| H4 | Rollback story | **fail** | `src/drishti/update.py` has no rollback path and no doc describes one |
| H5 | Published asset matches the tree | **unmeasured** | the release carries `drishti-windows-x64.proof.txt`, but matching it to a build of main needs the Windows builder |

## Where they stand

- **pass (20):** A1, A2, A3, A4, B1, B3, B4, C1, C2, C3, C5, D1, D5, E2, E4, G1, G2, G3, H2, H3
- **part (8):** B2, B5, B6, C4, E6, F4, G5, H1
- **fail (6):** A5, B7, E1, E3, E5, H4
- **unmeasured (11):** A6, C6, D2, D3, D4, F1, F2, F3, F5, G4, H5

Forty-five rows: the forty the plan asked for in eight groups of five, plus five
the measurement produced on its own (A6 OpenSSF Scorecard, B6 workflow minutes
per push, B7 ruff format, C6 dependency advisories, E6 README claims).

## What would have to change for the rest to be best

- **B5, the CI light**, still blocks the rest: the red streak ended, but no
  completed green `ci` exists yet on a commit after the fix, so a new failure is
  still indistinguishable from the old one until that run lands green. Watch run
  50106433455 (77db09b) and the run on 96b00bb, not the six older ones.
- **A5 branch protection** needs repository admin: require the `ci` check on
  `main` and no force pushes.
- **F1 to F5** need a Windows desktop in the loop; they cannot be measured from
  Linux, and a number invented for them would be worse than the gap.
- **D2 to D4** need a runner that will run the suite twice inside one window;
  the CI runner is the right place to publish those three numbers.
