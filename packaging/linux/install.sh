#!/bin/sh
# Drishti for Linux: install it into your home directory.
#
# What this does, in order: finds a Python 3.11 or newer, makes a private
# environment under ~/.local/share/drishti, installs the wheel that sits beside
# this script, writes two launchers into ~/.local/bin, adds a desktop entry and an
# icon, and then runs the first-run check so the first thing you see is what this
# machine can and cannot do.
#
# No root, no sudo, and nothing written outside your home directory. To undo it,
# run uninstall.sh from the same folder.
#
#   ./install.sh                 install and run the first-run check
#   ./install.sh --no-first-run  install only
#   ./install.sh --prefix DIR    put the launchers in DIR/bin (default ~/.local)
set -eu

VERSION="__VERSION__"
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
PREFIX="${DRISHTI_PREFIX:-$HOME/.local}"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
DATA="$DATA_HOME/drishti"
RUN_FIRST_RUN=1

usage() {
    sed -n '2,14p' "$0" | sed 's/^# \{0,1\}//'
}

while [ $# -gt 0 ]; do
    case "$1" in
        --prefix)
            [ $# -ge 2 ] || { printf '%s\n' "--prefix needs a directory" >&2; exit 2; }
            PREFIX=$2
            shift 2
            ;;
        --no-first-run)
            RUN_FIRST_RUN=0
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            printf 'unknown option: %s (try --help)\n' "$1" >&2
            exit 2
            ;;
    esac
done

say() { printf '%s\n' "$*"; }
fail() { printf '%s\n' "$*" >&2; exit 1; }

# The environment this is run from is not the environment the program should see.
# A PYTHONPATH left over from something else is read by pip before it installs
# anything, and a directory it cannot read fails the install with a traceback that
# names neither the program nor the fix.
unset PYTHONPATH PYTHONHOME PYTHONSTARTUP

WHEEL=$(ls "$HERE"/drishti-*.whl 2>/dev/null | head -n 1)
[ -n "$WHEEL" ] || fail "there is no drishti wheel beside this script. Unpack the whole tarball and run ./install.sh from inside it."

# 1. A Python new enough to run it. The package needs 3.11 for the syntax it uses,
#    and every distribution names the binary differently, so each candidate is asked
#    its version rather than trusted by name.
PY=""
for candidate in python3.13 python3.12 python3.11 python3; do
    if command -v "$candidate" >/dev/null 2>&1; then
        if "$candidate" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)' >/dev/null 2>&1; then
            PY=$candidate
            break
        fi
    fi
done
if [ -z "$PY" ]; then
    cat >&2 <<'MISSING'
Drishti needs Python 3.11 or newer, and this machine does not have it.

  Ubuntu 22.04   sudo apt install python3.12     (or: sudo add-apt-repository ppa:deadsnakes/ppa && sudo apt install python3.12)
  Ubuntu 24.04   sudo apt install python3.12
  Debian 12      sudo apt install python3.11
  Fedora         sudo dnf install python3.12
  Arch           sudo pacman -S python

Nothing has been changed on this machine.
MISSING
    exit 1
fi
say "python: $PY ($("$PY" -c 'import sys; print("%d.%d.%d" % sys.version_info[:3])'))"

# 2. The private environment. A missing venv module is the most common failure on
#    Debian and Ubuntu, and its own error names neither the package nor the fix.
mkdir -p "$DATA"
if ! "$PY" -m venv "$DATA/venv" >/dev/null 2>"$DATA/venv-error.txt"; then
    tail -n 3 "$DATA/venv-error.txt" >&2 || true
    rm -f "$DATA/venv-error.txt"
    fail "could not create $DATA/venv. On Debian and Ubuntu this is the python3-venv package: sudo apt install python3-venv"
fi
rm -f "$DATA/venv-error.txt"

# 3. The package itself. pip is told not to reach for a newer version of itself:
#    the wheel's dependencies are pinned, and an upgrade here is not part of them.
say "installing drishti $VERSION into $DATA/venv"
if ! "$DATA/venv/bin/python" -m pip install --disable-pip-version-check --no-input --quiet "$WHEEL[voice]" >"$DATA/install.log" 2>&1; then
    tail -n 15 "$DATA/install.log" >&2 || true
    fail "pip could not install $WHEEL (the whole log is $DATA/install.log)"
fi

# 4. Two launchers. They name the environment rather than relying on PATH, so they
#    keep working when another Python is first on PATH or the shell changes.
mkdir -p "$PREFIX/bin"
cat >"$PREFIX/bin/drishti" <<LAUNCHER
#!/bin/sh
exec "$DATA/venv/bin/drishti" "\$@"
LAUNCHER
cat >"$PREFIX/bin/drishti-client" <<LAUNCHER
#!/bin/sh
exec "$DATA/venv/bin/python" -m drishti.client "\$@"
LAUNCHER
chmod 0755 "$PREFIX/bin/drishti" "$PREFIX/bin/drishti-client"

# 5. The desktop entry and the icon, in the user's own XDG directories.
mkdir -p "$DATA_HOME/applications" "$DATA_HOME/icons/hicolor/256x256/apps"
sed "s|__EXEC__|$PREFIX/bin/drishti-client|" "$HERE/drishti.desktop" >"$DATA_HOME/applications/drishti.desktop"
cp "$HERE/drishti.png" "$DATA_HOME/icons/hicolor/256x256/apps/drishti.png"
if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$DATA_HOME/applications" >/dev/null 2>&1 || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -q -t "$DATA_HOME/icons/hicolor" >/dev/null 2>&1 || true
fi

say ""
say "installed:"
say "  $PREFIX/bin/drishti          the command line"
say "  $PREFIX/bin/drishti-client   the client (also in your application menu)"
say "  $DATA_HOME/applications/drishti.desktop"
say ""

case ":$PATH:" in
    *":$PREFIX/bin:"*) ;;
    *) say "note: $PREFIX/bin is not on your PATH. Add it, or call the launchers by their full path." ; say "" ;;
esac

if [ "$RUN_FIRST_RUN" = "1" ]; then
    "$PREFIX/bin/drishti" first-run || true
fi
