# Drishti for Linux

Drishti is a screen-and-voice agent: you say what you want done, it reads the screen,
and it clicks the control you named. This folder is the Linux build.

## What this machine needs

- A 64-bit Linux desktop with **X11**. Under Wayland the screen can be captured
  through the desktop portal, but **input is refused**: Wayland has no XTest to
  extend, and Drishti says so instead of half-working.
- **Python 3.11 or newer.** `install.sh` says the exact command for your
  distribution if it is missing.
- For reading the screen's controls: `gdbus` and `at-spi2-core`, which every
  GNOME, KDE, XFCE and MATE desktop already installs. Without them Drishti can still
  capture the screen and type, but it cannot name a control.
- For live microphone audio, install the system PortAudio runtime if it is missing
  (`sudo apt install libportaudio2` on Ubuntu/Debian, `sudo dnf install portaudio`
  on Fedora, or `sudo pacman -S portaudio` on Arch). The installer adds the
  Python microphone library to Drishti's own environment; it does not install
  system packages or request root. Typed use does not require PortAudio.
- Optional: `ffmpeg` for video files, `python3-gi` for the setup window.

## Install

```sh
tar xzf drishti-<version>-linux-x86_64.tar.gz
cd drishti-<version>-linux-x86_64
./install.sh
```

It installs into your home directory only: a private Python environment in
`~/.local/share/drishti`, launchers in `~/.local/bin`, and a desktop entry and icon
in `~/.local/share`. It needs no root and writes nothing outside your home.

At the end it runs `drishti first-run`, which lists every piece the product uses and
says, in one line each, whether this machine has it. Missing system packages are
named with the command that installs them; nothing is installed for you without
being asked.

## First run

```sh
drishti first-run        # what this machine can do, and what is missing
drishti doctor           # the engine's own health: display, keys, providers
drishti-client           # the client: one floating icon, no terminal
```

A model key is needed for a spoken or typed instruction to be planned. With none,
the desktop tools still work directly, and a task that needs a model fails with a
sentence naming the key it wanted. `OPENROUTER_API_KEY` is the shipped default.

To check the one thing this product exists for, on your own desktop, without a model:

```sh
drishti-client --click-name Save
```

It reads the focused window's controls, finds the one called Save, clicks its centre,
and prints which element it hit and where the pointer ended up. A name that matches
nothing exits 10 and names the nearest controls; two controls with one name is a
question and nothing is clicked.

## What was tested, and where

The Linux build is proved on a real X server with a real accessibility bus: a GTK
window is read as named controls, a control is found by the name a person would say,
XTest presses it and the application's own callback fires, and a line typed into an
entry found the same way is read back out of the application's tree. The artifact
itself is installed into a throwaway home directory and driven the same way before a
release is published, so what is tested is the tarball you downloaded, not a checkout.

## What is not there yet

- **The voice loop.** The push-to-talk chord and the floating pill exist and draw on
  X11, but this build's client does not open the talk loop with them on Linux.
  Typing an instruction and `--click-name` work.
- **Per-monitor scale.** X11 has no per-monitor scale factor at all: one scale
  applies to the whole screen, and a desktop that wants different sizes per monitor
  achieves it by other means. Drishti works in root-window pixels, which is what a
  click needs, and it cannot honour a per-monitor scale because X11 does not carry
  one. On a mixed-DPI X11 desktop, coordinates are still correct; what looks larger
  is drawn larger by the toolkit inside the same pixel space.
- **Wayland input**, as above: capture through the portal, input refused in words.

## Uninstall

```sh
./uninstall.sh            # remove the program, keep your config and history
./uninstall.sh --purge    # remove those too
```
