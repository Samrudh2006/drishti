# Good first issues

Six gaps that are real in this tree, small enough to finish in an afternoon, and
written for someone who has never read this code. Each one names the file it
lives in and the thing that would prove it fixed.

The rule this project applies to all of them is in
[`CONTRIBUTING.md`](../CONTRIBUTING.md): a test that has never been seen to fail
is a claim, not a proof. So every issue below ends with the check that has to go
red before the fix.

Each of these is filed in the tracker, and the number in its heading is the issue.
This file is the copy that travels with the code.

---

## 1. Nothing checks that the README's version and the code's version agree - [#4](https://github.com/Samrudh2006/drishti/issues/4)

**Where:** `README.md` (the paragraph under the download line),
`tests/test_documented_claims.py`, `src/drishti/__init__.py`

**What is wrong.** The README used to say that the release it describes and the
tree were the same version. That was true when 0.1.9 was cut and stopped being
true the moment `__version__` moved to `0.2.0` for the next release, and nothing
failed, because nothing compares the two. The sentence has since been corrected;
the missing check has not been written.

**Done when** `tests/test_documented_claims.py` carries a test that reads
`drishti.__version__` and fails when the README's version sentence disagrees with
it.

**How to prove it.** Write the test, run it green, then change one digit in the
README and watch it go red. Put the digit back.

---

## 2. `platform_id()` answers `system-machine` for a platform it does not know - [#5](https://github.com/Samrudh2006/drishti/issues/5)

**Where:** `src/drishti/update.py:281` (`platform_id`), and the TODO at
`src/drishti/update.py:31`

**What is wrong.** Anything that is not Windows x64, Linux x86_64 or macOS arm64
comes back as, say, `freebsd-x86_64`. That string matches no release asset, so
the person is told there is no build *for this computer* and given the name of a
platform that does not exist, instead of being told the platform is not
supported. Those are different sentences and only one of them is true.

**Done when** an unrecognised platform produces a named refusal, and
`tests/test_update_characterization.py` pins both sentences: the one for a
platform with no build, and the one for a platform that is not supported at all.

**How to prove it.** The new test fails on today's code, because today's code
returns the fallback string.

---

## 3. The downgrade refusal has two paths, and only one of them is reachable - [#6](https://github.com/Samrudh2006/drishti/issues/6)

**Where:** `src/drishti/update.py:29` (the TODO), `:459` (the release picker),
`:523` (the manifest check)

**What is wrong.** The release picker already skips any release whose version is
not strictly newer, so by the time the manifest is checked, "The update would go
back to an older version" can only be reached when a manifest disagrees with the
tag it came from. The TODO says the message is unreachable. A rule that is
enforced twice, once where it cannot fire, is a rule a reader cannot follow.

**Done when** one of the two is chosen and written down: either the unreachable
branch is deleted and the docstring says the release picker is the gate, or the
manifest check becomes the only gate and a test drives it with a manifest whose
version is older than the tag it was published under.

**How to prove it.** The test you write fails before the change. If you delete
the branch instead, the proof is a test that the picker still skips an older
release.

---

## 4. The macOS job has been red since `c94b2f5`, and the cause is a test hook - [#7](https://github.com/Samrudh2006/drishti/issues/7)

**Where:** `tests/conftest.py:205` (`pytest_sessionfinish`)

**What is wrong.** `docs/PLATFORMS.md` names the cause: the session-finish hook
reads `session.config.stash`, and a stand-in session in the suite has no
`config`. So the job that would say what macOS breaks on has been red on
something that is not macOS, and the platform table has to keep saying "never
run" about a machine CI is already paying for.

**Done when** the hook tolerates a session with no `config` (or the stand-in
carries one), and the `macos` job in `.github/workflows/ci.yml` is green at a
head where nothing else changed.

**How to prove it.** Reproduce the `AttributeError` locally with the test that
uses the stand-in session, then show it gone. The macOS lane is the confirmation,
not the proof.

---

## 5. `docs/PLATFORMS.md` points at "patch 0004 in the queue", and the queue is not in the tree - [#8](https://github.com/Samrudh2006/drishti/issues/8)

**Where:** `docs/PLATFORMS.md`, in the paragraph about the macOS job

**What is wrong.** A reader is told the macOS red is fixed by a patch in a queue
they cannot open. `patches/` in this repository holds one directory,
`windows-changed-rect`, and no patch 0004. A document that sends someone to a
thing that is not there is the exact failure `scripts/ci/doc_refs_check.py`
exists to catch, and it cannot catch a name without a path.

**Done when** the sentence names something a stranger can open: the file the fix
touches, the commit it landed in, or where the queue lives if it is kept outside
the repository.

**How to prove it.** The check that matters is a person following the sentence.

---

## 6. A stop test fails only when two files run in one invocation - [#9](https://github.com/Samrudh2006/drishti/issues/9)

**Where:** `docs/known-faults.md` ("A stop test that fails only when two files
run in one invocation"), `tests/test_engine_multi_task.py`,
`tests/test_stop_keeps_what_was_sent.py`

**What is wrong.** This reproduced once and has not since:

```
python -m pytest tests/test_engine_multi_task.py tests/test_stop_keeps_what_was_sent.py
```

Each file passes alone, the pair passes in the other order, and the file passes
on `main`. The shape is shared state between two files that each start their own
server, which is why the fault is written down rather than closed.

**Done when** either the shared state is found and fixed, or the file carries the
exact command, how many runs it took to reproduce, and the shape of the failure,
so the next person starts where the last one stopped instead of guessing.

**How to prove it.** Run the command above enough times to say whether it
reproduces today, and write down the count. A test that fails one time in twenty
is still a test that will fail in CI.
