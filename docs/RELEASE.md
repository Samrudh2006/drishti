# Cutting a release

A release is five steps in a fixed order, and the order is the point: the installer is
proven on the exact tree before anything is published, so a red build costs a re-dispatch
rather than a bad asset on a tag nobody can take back.

Every command below is run from the repository root with `gh` authenticated and the token
in the environment.

## 0. Before anything

The gate for a release is the Windows check, not the Linux one:

- `ci` green on the head, Windows jobs included. The Windows lane is the only place the
  window enumeration and the element walk run on the platform we ship.
- `windows-313`'s own comment in `ci.yml` requires **two** green runs before that job
  gates. If the head has one, run the second before tagging.
- `windows-installer` green **on that head** (step 2 below). Its two historical successes
  were on `f132c4a` and on `4777288`, the v0.1.9 head, which is the head we shipped.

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

## 3. Tag

```
git tag -a v0.1.10 -m "Drishti 0.1.10"
git push origin v0.1.10
```

The tag push triggers `windows-installer` again for the release copy. Wait for it before
publishing: that run is the one whose artefact is uploaded.

## 4. Publish

The publish step is manual - no workflow creates the release, so these commands are the
release:

```
gh release create v0.1.10 \
  --title "Drishti 0.1.10" \
  --notes-file docs/release-notes/v0.1.10.md \
  "Drishti-windows-x64-setup.exe#Drishti 0.1.10 (Windows x64 installer)"
```

The asset is `Drishti-windows-x64-setup.exe` from the `windows-installer` artefact of the
tag run. Release notes live in `docs/release-notes/<tag>.md` and are written from the
commits that landed since the previous tag, in the order a person meets them.

## 5. Verify what a person will actually download

```
gh release view v0.1.10 --json assets --jq '.assets[] | {name, size, url}'
sha256sum Drishti-windows-x64-setup.exe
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
