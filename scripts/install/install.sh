#!/bin/sh
# Drishti for Linux: fetch the release, check it, hand it to the installer it carries.
#
#   curl -fsSL https://raw.githubusercontent.com/Samrudh2006/drishti/main/scripts/install/install.sh | sh
#
# Read it before you run it. The line above fetches this file from the branch named in
# its path, so this is the file, and the same file is readable here:
#   https://github.com/Samrudh2006/drishti/blob/main/scripts/install/install.sh
#
# What it does, in this order, and nothing else:
#   1. refuses, in one sentence, on anything that is not Linux x86_64
#   2. reads the newest release from the GitHub API and takes the tarball's URL from it
#   3. downloads the tarball and the .sha256 published beside it
#   4. compares the two digests and stops unless they are equal
#   5. unpacks it in a temporary directory and runs the install.sh inside it
#
# It needs no root. The installer in the tarball puts a private environment in
# ${XDG_DATA_HOME:-~/.local/share}/drishti and the launchers in ${XDG_BIN_HOME:-~/.local/bin},
# and writes nothing outside those paths. This script writes nothing outside a
# temporary directory of its own, which it removes.

set -eu

say() { printf '%s\n' "$*"; }
die() { say "$*"; exit 1; }

os=$(uname -s 2>/dev/null || echo unknown)
arch=$(uname -m 2>/dev/null || echo unknown)

if [ "$os" != "Linux" ]; then
  if [ "$os" = "Darwin" ]; then
    die "This is the Linux install script and this is macOS, so nothing was downloaded. The macOS build is a .dmg from https://github.com/Samrudh2006/drishti/releases and there is no one-line install for it yet."
  fi
  die "This is the Linux install script and this is $os, so nothing was downloaded. The Windows script is https://github.com/Samrudh2006/drishti/blob/main/scripts/install/install.ps1"
fi

case $arch in
  x86_64|amd64) ;;
  *)
    die "The Linux build is x86_64 only so far and this is $arch, so nothing was downloaded. A source install works on any architecture: https://github.com/Samrudh2006/drishti#install"
    ;;
esac

if command -v curl >/dev/null 2>&1; then
  fetch() { curl -fsSL --retry 2 --connect-timeout 20 "$1"; }
  download() { curl -fsSL --retry 2 --connect-timeout 20 -o "$2" "$1"; }
elif command -v wget >/dev/null 2>&1; then
  fetch() { wget -q -O - "$1"; }
  download() { wget -q -O "$2" "$1"; }
else
  die "Neither curl nor wget is installed, so nothing was downloaded. Install one of them and run the same line again."
fi

# The launcher the installer writes, and the only thing this script needs to know about
# what is already installed. Both paths follow the installer in the tarball: it puts the
# launchers under $PREFIX/bin, and its $PREFIX is DRISHTI_PREFIX, defaulting to ~/.local.
bin_dir=${DRISHTI_PREFIX:-$HOME/.local}/bin
data_dir=${XDG_DATA_HOME:-$HOME/.local/share}/drishti
have=""
if [ -x "$bin_dir/drishti" ]; then
  have=$("$bin_dir/drishti" --version 2>/dev/null | awk 'NF { print $NF }') || have=""
  case $have in
    [0-9]*.[0-9]*) have=${have#v} ;;
    *) have="" ;;
  esac
fi

api=https://api.github.com/repos/Samrudh2006/drishti/releases/latest
releases=https://github.com/Samrudh2006/drishti/releases
json=$(fetch "$api") || die "Could not reach github.com, so nothing was downloaded and nothing changed. Check the connection and run the same line again."

version=$(printf '%s\n' "$json" | sed -n 's/.*"tag_name": *"\([^"]*\)".*/\1/p' | head -n 1)
asset_url=$(printf '%s\n' "$json" | sed -n 's/.*"browser_download_url": *"\([^"]*linux-x86_64\.tar\.gz\)".*/\1/p' | head -n 1)
digest_url=$(printf '%s\n' "$json" | sed -n 's/.*"browser_download_url": *"\([^"]*linux-x86_64\.tar\.gz\.sha256\)".*/\1/p' | head -n 1)

if [ -z "$asset_url" ]; then
  die "The newest release (${version:-unknown}) publishes no Linux tarball, so nothing was downloaded. Until one does, the source install works: https://github.com/Samrudh2006/drishti#install"
fi
if [ -z "$digest_url" ]; then
  die "Release ${version:-unknown} publishes no .sha256 beside the tarball, so there is nothing to check a download against and nothing was installed. Get it by hand from $releases"
fi
if [ -n "$have" ] && [ "$version" = "v$have" ]; then
  say "Drishti $have is already installed and $version is the newest release, so nothing was downloaded."
  exit 0
fi
if [ -n "$have" ]; then
  say "Drishti $have is installed in $data_dir; upgrading to $version."
elif [ -d "$data_dir" ]; then
  say "Drishti is installed in $data_dir; reinstalling $version."
fi

tmp=$(mktemp -d "${TMPDIR:-/tmp}/drishti-install.XXXXXX") || die "Could not make a temporary directory, so nothing was downloaded."
trap 'rm -rf "$tmp"' EXIT HUP INT TERM

tarball=$tmp/drishti.tar.gz
download "$asset_url" "$tarball" || die "The download failed, so nothing was installed. Check the connection and run the same line again."
download "$digest_url" "$tmp/digest" || die "The published .sha256 did not download, so there is nothing to check the tarball against and nothing was installed."

# `sha256sum` writes "<digest>  <name>"; a digest published on its own line has no
# name after it, and both are read the same way.
want=$(awk 'NR == 1 { print $1 }' "$tmp/digest" | tr 'A-F' 'a-f')
case $want in
  ""|*[!0-9a-f]*)
    die "The published .sha256 is not a SHA-256 digest, so nothing was installed. Get the tarball by hand from $releases"
    ;;
esac
if [ ${#want} -ne 64 ]; then
  die "The published .sha256 is not a SHA-256 digest, so nothing was installed. Get the tarball by hand from $releases"
fi

if command -v sha256sum >/dev/null 2>&1; then
  got=$(sha256sum "$tarball" | sed -n '1s/[[:space:]].*//p')
elif command -v shasum >/dev/null 2>&1; then
  got=$(shasum -a 256 "$tarball" | sed -n '1s/[[:space:]].*//p')
else
  die "Neither sha256sum nor shasum is installed, so the download cannot be checked and nothing was installed."
fi

if [ "$got" != "$want" ]; then
  die "The download does not match the published SHA-256, so nothing was installed and nothing was run.
  published:  $want
  downloaded: $got"
fi
say "The download matches the published SHA-256."

mkdir -p "$tmp/tree"
tar -xzf "$tarball" -C "$tmp/tree" || die "The tarball did not unpack, so nothing was installed."
inner=$(find "$tmp/tree" -maxdepth 2 -name install.sh -type f | head -n 1)
if [ -z "$inner" ]; then
  die "The tarball carries no install.sh, so nothing was installed. Get it by hand from $releases"
fi

say "Installing ${version:-Drishti} with the installer in the tarball ..."
sh "$inner" "$@"

say "Drishti ${version#v} is installed. Start it with: drishti-client"
