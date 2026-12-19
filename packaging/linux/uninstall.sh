#!/bin/sh
# Remove what install.sh put on this machine, and nothing else.
#
# By default the program goes and your own data stays: the config folder with your
# keys, notes and journal is left where it is, because reinstalling should not cost
# you the history you built. --purge removes that too.
#
#   ./uninstall.sh            remove the program, keep your config
#   ./uninstall.sh --purge    remove the program and your config
set -eu

PREFIX="${DRISHTI_PREFIX:-$HOME/.local}"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
DATA="$DATA_HOME/drishti"
PURGE=0

while [ $# -gt 0 ]; do
    case "$1" in
        --prefix)
            [ $# -ge 2 ] || { printf '%s\n' "--prefix needs a directory" >&2; exit 2; }
            PREFIX=$2
            shift 2
            ;;
        --purge)
            PURGE=1
            shift
            ;;
        -h|--help)
            sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'
            exit 0
            ;;
        *)
            printf 'unknown option: %s\n' "$1" >&2
            exit 2
            ;;
    esac
done

say() { printf '%s\n' "$*"; }

for launcher in "$PREFIX/bin/drishti" "$PREFIX/bin/drishti-client"; do
    if [ -e "$launcher" ]; then
        rm -f "$launcher"
        say "removed $launcher"
    fi
done
for entry in "$DATA_HOME/applications/drishti.desktop" "$DATA_HOME/icons/hicolor/256x256/apps/drishti.png"; do
    if [ -e "$entry" ]; then
        rm -f "$entry"
        say "removed $entry"
    fi
done
if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$DATA_HOME/applications" >/dev/null 2>&1 || true
fi
if [ -d "$DATA" ]; then
    rm -rf "$DATA"
    say "removed $DATA (the private environment)"
fi

if [ "$PURGE" = "1" ]; then
    if [ -d "$CONFIG_HOME/drishti" ]; then
        rm -rf "$CONFIG_HOME/drishti"
        say "removed $CONFIG_HOME/drishti (your config, keys, notes and journal)"
    fi
else
    say ""
    say "your config and history are still in $CONFIG_HOME/drishti"
    say "run ./uninstall.sh --purge to remove those as well"
fi
