# Cutting a release

A release is five steps in a fixed order, and the order is the point: the installer is
proven on the exact tree before anything is published, so a red build costs a re-dispatch
rather than a bad asset on a tag nobody can take back.

Every command below is run from the repository root with `gh` authenticated and the token
in the environment.

## 0. Before anything

**A merge reads the `ci` run's own conclusion for that exact head, never a commit's check
list.** The check-runs endpoint answers with the checks that exist *so far*, so a run that
has not started yet reads as "nothing pending, nothing failed" - an absence that looks
exactly like green. On 22 December 2026 #87 was merged that way six minutes before its run
finished, and main went red on six tests. If the run does not exist yet, that is not green,
it is not-yet:

```
gh api "repos/Samrudh2006/drishti/actions/runs?head_sha=<sha>" \
  --jq '.workflow_runs[] | select(.name == "ci") | "\(.id) \(.status) \(.conclusion)"'
```

Merge only when that line says `completed` and `success`.

**A claim scoped to an old commit is not a defence for the current build.** The public
pages carry sentences about a version and the commit they were checked against:
`docs/compare.html` says the consent gate was verified in "the v0.2.0 source at
fa338a6f", and three releases have shipped since. A sentence that was true of one commit
says nothing about the tree being tagged. Before a release, every claim on a public page
that names a version or a commit is re-read against the head being released; one that no
longer holds is fixed or removed, not left standing because it was true when it was
written.

The gate for a release is the Windows check, not the Linux one:

- `ci` green on the head, Windows jobs included. The Windows lane is the only place the
  window enumeration and the element walk run on the platform we ship.
- `windows-313`'s own comment in `ci.yml` requires **two** green runs before that job
  gates. If the head has one, run the second before tagging.
- `windows-installer` green **on that head** (step 2 below). Its two historical successes
  were on `f132c4a` and on `4777288`, the v0.1.9 head, which is the head we shipped.

### What this gate does not check

The installer job's own checks are: it installs silently, the Add or Remove entry is there
with its uninstall command, the installed version matches the tag, the program comes up to
the first-run page, pressing the icon opens no browser tab, and the chord reaches the client
from another application's focus. **None of them types anything.** Typing is proved in
`client-exe.yml` ("the exe types into Notepad, and its click is counted by the button it
clicks"), which is not part of this gate and does not have to be green to tag. So a green
`windows-installer` run is a build that installs and opens; it is not a build whose typing
works. Until typing is one of the installer's own checks, or `client-exe` is part of this
gate, read a green installer as an installable build and prove typing separately before
publishing.

## 1. Decide the number

`src/drishti/__init__.py` holds `__version__`, and the installer job fails when the
installed program's version disagrees with the tag. So the bump is the first edit, on a
branch, through the normal gate.

Pick the part by what the release changes for a person:

- **patch** - fixes only; nothing new to learn, nothing that changes what an existing
  instruction does.
- **minor** - new capability a person can use (a new command, a new lane, a new verb),
  with the old behaviour intact.
- **major** - a change that makes an existing habit wrong: a renamed command, a mode that
  now asks when it did not, a protocol that no longer accepts an old client.
## The Linux artifact

Linux ships from the same tag as a tarball, and it is built rather than assembled by
hand:

1. `python scripts/ci/linux_package.py` writes
   `dist/drishti-<version>-linux-x86_64.tar.gz` - the wheel, `install.sh`,
   `uninstall.sh`, the desktop entry, the icon, `README-linux.md` and `SHA256SUMS`.
2. `dbus-run-session -- xvfb-run -a -s "-screen 0 1440x900x24" python
   scripts/ci/linux_artifact_check.py dist/drishti-*-linux-x86_64.tar.gz` installs it
   into a throwaway home and drives a real application with it. It prints PASS, FAIL
   or COULD NOT PROVE per claim, and the `linux-artifact` job runs the same two
   commands on every push, so a red one here is a regression rather than a surprise.
3. Attach **two** assets to the release: `drishti-<version>-linux-x86_64.tar.gz`
   and `drishti-<version>-linux-x86_64.tar.gz.sha256`, same name plus `.sha256`.
   Both are written by the packaging script, so the digest always describes the
   file beside it. The one-line installer downloads the asset and its `.sha256`,
   hashes both and refuses before unpacking when they disagree - a release with
   the tarball and no digest is a dead front door that reads as our bug. The
   `SHA256SUMS` inside the tarball is for the person who already has it and is
   **not** a substitute for the published digest. Take the size and sha256 from
   the **downloaded** file, the same rule as the Windows asset in step 4 above.
4. v0.1.9 carries two assets, the Windows setup exe and its `.sha256`, and no Linux
   tarball. The first release that carries one is the first release on which the
   Linux install line works; the notes for it should say so, because until then the
   line is correct and refuses.
5. The release notes say what the Linux build does not do yet: the voice loop is not
   wired into the client, input is refused on Wayland, and per-monitor scale is not
   expressible on X11. `docs/LINUX.md` carries the same list for the person reading
   the install page.


## 2. Prove the installer on the exact tree, before the tag

```
gh workflow run windows-installer.yml --ref <branch-or-sha>
gh run watch <run-id>            # or: gh run list --workflow=windows-installer --limit 1
```

This builds the installer, installs it silently on a Windows runner, checks the
Add-or-Remove entry and its uninstall command, runs a first task through the installed
program, uninstalls it, and checks what it left behind. Nothing is published by it.

If it is red: **nothing has been published**, so fix and dispatch again. Do not tag and
hope - the tag is what makes the asset public, and a tag with no good asset is worse than
a late release.

One step in that job cannot pass as it stands, and it is worth knowing before the first
dispatch: `the packaged brain can read a window's elements` looks for the lines
`element tree (UIA)` and `element actions (UIA patterns)`, and `drishti live --check` prints
`ok  element tree: uiautomation` and `ok  element actions: Invoke, SetValue, Select: the
pointer stays put` (`src/drishti/readiness.py`, `Piece.line()`). The match never fires, so
the step throws "the packaged brain did not report the element tree at all" on any build,
before the installer is made. Fix the two patterns to `element tree` and `element actions`
first, and note that the check then proves the module is in the bundle and not that a window
was read.

## 3. Tag

```
git tag -a v0.2.0 -m "Drishti 0.2.0"
git push origin v0.2.0
```

The tag push triggers `windows-installer` again for the release copy. Wait for it before
publishing: that run is the one whose artefact is uploaded.

## 4. Publish

The publish step is manual - no workflow creates the release, so these commands are the
release:

```
gh release create v0.2.0 \
  --title "Drishti 0.2.0" \
  --notes-file docs/release-notes/v0.2.0.md \
  "Drishti-0.2.0-setup.exe#Drishti 0.2.0 (Windows x64 installer)"
```

The asset is `packaging/Output/Drishti-<version>-setup.exe` from the `windows-installer`
artefact of the tag run, under the name the release publishes it as. The artefact also
carries a copy named `Drishti-windows-x64-setup.exe`, and that is not the name to publish:
v0.1.9's asset is `Drishti-0.1.9-setup.exe`, and `docs/release-notes/v0.2.0.md` names the
same shape for this one. Release notes live in `docs/release-notes/<tag>.md` and are written
from the commits that landed since the previous tag, in the order a person meets them.

## 5. Verify what a person will actually download

```
gh release view v0.2.0 --json assets --jq '.assets[] | {name, size, url}'
sha256sum Drishti-0.2.0-setup.exe
```

- The published size and sha256 must match the file the job produced. If they do not, the
  upload is wrong and the release is replaced, not explained.
- Install it once on a Windows machine and run one task. **An installer nobody installed
  is a candidate, not a release.** If no Windows machine is to hand, say so in the release
  notes rather than implying it was installed.
- The one-line installer, run once on a Windows runner before the docs point at the new
  release: `gh workflow run windows-session.yml` and read the `install-line` job. It
  installs the published release through `scripts/install/install.ps1`, and it fails
  unless the digest was checked and the entry in Add or remove programs carries the new
  version. `install.ps1` is not executed anywhere else.

## What has gone wrong before, so it does not again

- v0.1.1 installed a program that said 0.1.0, and the first v0.1.3 build installed one that
  said 0.1.2, because `__version__` was not bumped before the tag. The installer job now
  fails on that disagreement; bump first anyway.
- A release has been published from a tree whose Windows lane was red. The rule that
  stopped it: **never publish the Release until the Windows check passes.**
