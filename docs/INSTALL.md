# Install

| Platform | Today | One line from a terminal |
|---|---|---|
| Windows | an installer published on every release; unsigned, so Windows warns once | yes |
| Linux | the script is here; the tarball it fetches ships from the first release that publishes one, and 0.1.9 does not | yes, and it refuses in one sentence until then |
| macOS | no published build yet, so no line | no |

The Windows line works today. The Linux line exists and is proved, and it refuses today
because the tarball it fetches is not published yet - the Linux section says so before it
gives the command rather than after. macOS has nothing to install.

## Read the script before you run it

Piping a script into a shell is a trust ask, and the answer to it is not "trust us". Both
scripts are short, they are in this repository, and the line you are about to run fetches
exactly the file you can read at these links:

- Windows: `scripts/install/install.ps1` - [read it](https://github.com/Samrudh2006/drishti/blob/main/scripts/install/install.ps1)
- Linux: `scripts/install/install.sh` - [read it](https://github.com/Samrudh2006/drishti/blob/main/scripts/install/install.sh)

Each one does five things and nothing else: it says what is already installed, reads the
newest release's asset list from the GitHub API, downloads the file **and the `.sha256`
published beside it**, hashes the download and stops unless the two agree, then runs the
installer it just checked. Nothing is unpacked, run or kept when the digest does not
match. Neither script names a release tag: the tag comes from the release listing, so a
new release needs no change here and a stale tag cannot hand you an old build.

They are served from the `main` branch, so what you read is what you run. They are not
versioned, which is the trade: a fix reaches you immediately, and there is no pinned
version to audit. If you want a fixed one, download the asset by hand from
[the releases page](https://github.com/Samrudh2006/drishti/releases) and check it against
the digest on the release page.

## Windows

```powershell
irm https://raw.githubusercontent.com/Samrudh2006/drishti/main/scripts/install/install.ps1 | iex
```

It installs for your account only, into `%LOCALAPPDATA%\Programs\Drishti`, with a Start
menu entry and an uninstaller in Settings > Apps. It needs no administrator and no
winget, and it starts nothing in the background. Settings and task history appear under
`%APPDATA%\drishti` the first time you run it.

The three states, in one sentence each:

- **Already installed and current:** `Drishti 0.1.9 is already installed, so nothing was downloaded.`
- **No network:** `Could not reach github.com, so nothing was downloaded and nothing changed.`
- **Not Windows:** `This is the Windows install script and this is not Windows, so nothing was downloaded.`

An older version installed is an upgrade in place, and Drishti must not be running when
it happens: the installer refuses to replace a running copy, and the script says so
before it downloads rather than after it fails.

### winget, and why it is not the front door

`winget install --id Samrudh2006.Drishti` does not work yet. The manifest is in review at
[microsoft/winget-pkgs#510045](https://github.com/microsoft/winget-pkgs/pull/510045),
opened on 18 December with validation passed; winget availability depends on that
review, and a merge is the community repository's decision, not ours. Until it merges,
the line above is the one that installs Drishti today. The same is true of
`winget upgrade`: a package that is not in the repository cannot be upgraded from it.

Scoop is separate and works today, from a bucket of ours:

```powershell
scoop bucket add drishti https://github.com/Samrudh2006/scoop-drishti; scoop install drishti
```

That is the installer unpacked rather than run, so nothing appears in Settings > Apps and
`scoop uninstall drishti` removes all of it.

### By hand

[The releases page](https://github.com/Samrudh2006/drishti/releases) carries
`Drishti-<version>-setup.exe` and a `.sha256` beside it. It is unsigned, so Windows shows
"Windows protected your PC" on the first run: More info, then Run anyway. That warning is
about the certificate, not about the download, and the digest is how you check the
download itself:

```powershell
certutil -hashfile Drishti-0.1.9-setup.exe SHA256
```

## Linux

**Not installable this way tonight.** v0.1.9 publishes the Windows installer only, so the
line below stops with `The newest release (v0.1.9) publishes no Linux tarball, so nothing
was downloaded` and names the source install as the way in. It needs a release that
publishes `drishti-<version>-linux-x86_64.tar.gz` **and its `.sha256`**; nothing in the
script changes when one does. What works today is
[the source install](https://github.com/Samrudh2006/drishti#install).

```sh
curl -fsSL https://raw.githubusercontent.com/Samrudh2006/drishti/main/scripts/install/install.sh | sh
```

It needs no root. The installer inside the tarball puts a private environment in
`${XDG_DATA_HOME:-~/.local/share}/drishti`, the `drishti` and `drishti-client` launchers in
`~/.local/bin`, and a menu entry and icon under `~/.local/share`; the wrapper itself
writes only to a temporary directory, which it removes. `--prefix DIR` installs
somewhere else, and `--no-first-run` skips the first-run page.

The three states, in one sentence each:

- **Already installed and current:** `Drishti 0.1.9 is already installed and v0.1.9 is the newest release, so nothing was downloaded.`
- **No network:** `Could not reach github.com, so nothing was downloaded and nothing changed.`
- **Wrong platform:** `This is the Linux install script and this is macOS, so nothing was downloaded.`

The build is x86_64 only so far. On another architecture the script says so and stops
rather than handing you a binary that cannot run.

## macOS

There is no published macOS build yet, so there is no line to run and this page will not
invent one. The code is in the tree and no Mac has run it; the `.dmg` and a Homebrew cask
are written and unlanded. When they land this page will carry the cask's line and nothing
else. A cask pins the digest it installs, puts `Drishti.app` in `/Applications`, and is a
file a person can read in a repository; a second downloader that piped a script into a
shell would be a second thing to trust for no gain, and on macOS it would also strip the
quarantine flag that makes the system ask before an unsigned app runs.

## What the scripts will not do

- They do not add a PATH entry, a scheduled task, a service, or an autostart entry.
- They do not install Python, Ollama or a model. Drishti needs a model to act; the
  installer does not fetch one, and nothing is downloaded for you behind your back.
- They do not run as administrator, and they do not ask to.
- They do not keep the download when the digest does not match.

## Uninstall

- **Windows:** Settings > Apps > Drishti. Task history and settings live in
  `%APPDATA%\drishti` and are kept; delete that folder to remove them too.
- **Linux:** the `uninstall.sh` the tarball carries removes exactly what the installer
  wrote and keeps your config unless you pass `--purge`.
- **macOS:** nothing is installed yet.
