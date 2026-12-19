# Linux

Drishti runs on a Linux desktop. This page says how to install it, what it does
there, and exactly what has been tested - and, at the bottom, what it does not do
yet, because a page that only lists the wins is advertising.

## Install

No release carries a Linux tarball yet: v0.1.9 is the newest and has the Windows
setup exe and its `.sha256`, nothing else. The first release that carries
`drishti-<version>-linux-x86_64.tar.gz` and its `.sha256` is the first on which this
section works. Until then, build the tarball from a checkout with
`python scripts/ci/linux_package.py`.

Download `drishti-<version>-linux-x86_64.tar.gz` from the releases page, then:

```sh
tar xzf drishti-<version>-linux-x86_64.tar.gz
cd drishti-<version>-linux-x86_64
./install.sh
```

`install.sh` needs no root and writes nothing outside your home directory. It:

1. finds a Python 3.11 or newer (`python3.13`, `3.12`, `3.11`, then `python3`),
   and stops with the exact command for your distribution if there is none;
2. makes a private environment at `~/.local/share/drishti/venv`;
3. installs the wheel that ships beside it;
4. writes `drishti` and `drishti-client` into `~/.local/bin`;
5. adds `drishti.desktop` and a 256 px icon to `~/.local/share`, so it appears in
   your application menu;
6. runs `drishti first-run`.

`./install.sh --no-first-run` stops before step 6, and `--prefix DIR` puts the
launchers in `DIR/bin`.

To remove it: `./uninstall.sh` removes the launchers, the menu entry, the icon and
the private environment, and leaves your config and history in
`~/.config/drishti`. `./uninstall.sh --purge` removes those too.

## What it needs

| Piece | Why | If it is missing |
|---|---|---|
| X11 desktop | capture and input are X11's; Wayland has no XTest to extend | Drishti captures through the portal under Wayland and **refuses input in words** |
| Python 3.11+ | the package's floor | `install.sh` prints the command for your distribution |
| `gdbus`, `at-spi2-core` | the accessibility tree: naming a control needs it | `sudo apt install libglib2.0-bin at-spi2-core`; capture and typing still work without it |
| `python3-gi` | the setup window (optional) | the page opens in a browser instead |
| `ffmpeg` | video files (optional) | a request for a video refuses and names ffmpeg |

`drishti first-run` reports every piece on the machine it is run on, one line each,
and names the command for anything missing. It never says "needs Windows" on Linux:
the Linux rows describe the Linux desktop.

## First run

```sh
drishti first-run     # every piece, and what is missing
drishti doctor        # display, accessibility bus, keys, providers
drishti-client        # the client: a floating icon, no terminal
```

An instruction that needs a model needs a key. `OPENROUTER_API_KEY` is the shipped
default; a local model through Ollama needs no key. With neither, the desktop tools
still work directly and a model-needing task fails with a sentence naming the key.

The one command worth running on your own desktop first, because it needs no model
and it is the thing this product exists for:

```sh
drishti-client --click-name Save
```

It reads the focused window's controls, finds the one named Save, clicks its centre,
and prints which element it hit, where the pointer ended up, and whether the control
acted - which it does not claim to know. Exit 0 is a click at the right control,
10 is a name that matched nothing (with the nearest titles printed), and a name two
controls share is a question: nothing is clicked.

## What was tested, and how

Every claim below is a run, not a reading of the code.

- **The artifact, installed.** CI builds the tarball, unpacks it into a throwaway
  home, runs its own `install.sh`, and then uses the launchers it wrote. Nothing is
  imported from the checkout, so what is tested is the download
  (`scripts/ci/linux_artifact_check.py`, the `linux-artifact` job in
  `.github/workflows/ci.yml`).
- **A real application, driven.** The installed client clicks a control by name in a
  GTK window whose button's own callback writes a marker file - a click that merely
  returned 0 leaves the file absent. With gedit present, the check changes a
  document's buffer, clicks "Save" by name, and reads the saved file back from disk.
- **The tree, the press and the read-back.** A test drives a GTK window over AT-SPI
  end to end: it reads the tree, resolves "Save" through the resolver the client
  clicks with, presses the element's own box through XTest, types into an entry found
  the same way, and reads the line back out of the application's tree. It is the
  named-control test in the platform series, run by the same CI job.
- **The focused application.** With a window manager and more than one application
  open, the tree read is the focused application's, matched by the active window's
  title. When it cannot tell - two or more applications and no window whose title
  matches the one in front - it refuses with that sentence and reads nothing, rather
  than acting on the first application that registered. A person who reads "cannot
  tell which application is in front" learns something; a person whose click lands in
  the wrong program learns to stop trusting the product.
- **The first-run path.** `drishti first-run` on a Linux desktop lists the seven
  pieces with Linux answers, and names the apt command for the accessibility bus.

## What it does not do yet

- **The voice loop.** The push-to-talk chord (`XGrabKey`) and the floating pill exist
  and are tested on X11, but this build's client does not open the talk loop with
  them. Typing an instruction and `--click-name` work; holding Ctrl+Alt+Space does
  not yet start a run.
- **Per-monitor scale.** Wayland works; X11 has one grid, so every display reports
  1.0, an app on a high-DPI monitor looks larger in the frame, and a frame wider than
  1920 is scaled down by a whole factor. Drishti works in root-window pixels, which is
  what a click needs, and it cannot honour a per-monitor scale because X11 does not
  carry one. **If a click lands in the wrong place on a two-monitor X11 desktop, the
  cause to look for is the monitor's origin rather than scaling** - the element's box
  is already in root coordinates and nothing adds an origin to it, so a box that is
  off is a reader problem, not a scale one.
- **Wayland input.** Capture goes through the desktop portal; a pointer or key event
  is refused in words, because XTest extends an X server and a Wayland session has
  none. Under XWayland the display list reports one monitor for the whole output.
- **The pill and the hotkey in the talk loop**, as above: both are implemented and
  tested on their own, neither is wired into the client's voice path yet.
