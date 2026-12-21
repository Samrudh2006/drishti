#!/usr/bin/env bash
# Fetches the prebuilt sherpa-onnx Android JNI libraries (Apache-2.0) into the app's jniLibs.
#
# The libraries are not in this repository: 36 MB of .so makes every clone heavy forever, and a
# repository that ships a fetcher for a binary should not also carry the binary. Every file is
# pinned by sha256, so a build cannot quietly get different ones.
#
# Usage: voice-module/tools/fetch_jni.sh [app/src/main/jniLibs] [version]
set -euo pipefail

DEST="${1:-app/src/main/jniLibs}"
VERSION="${2:-2.0.4}"
ABI="${ABI:-arm64-v8a}"
URL="https://github.com/k2-fsa/sherpa-onnx/releases/download/v${VERSION}/sherpa-onnx-v${VERSION}-android.tar.bz2"

# name, size, sha256 - measured from the v2.0.4 tarball
MANIFEST="
libonnxruntime.so 22249560 33847ad43bffe204699fd4a27f7f3603452a8cdaf2f9a44983a0bc31ffcf2da1
libsherpa-onnx-c-api.so 6535656 bec2eeb657c96ed3bc50c309f7b3b7056d388d3cdc657f9404905f9069553751
libsherpa-onnx-cxx-api.so 1490296 365a6af356ab2932dbaaa1712a759f507ef75788248c2ddc5b6b82d2c02affab
libsherpa-onnx-jni.so 6957408 1df70a2f964d0a5d0ecc91c68fb989c2d3e65a012da20d64e7118994dac49853
"

have_all() {
  while read -r name size sha; do
    [ -z "$name" ] && continue
    local f="$DEST/$ABI/$name"
    [ -f "$f" ] || return 1
    [ "$(sha256sum "$f" | cut -d' ' -f1)" = "$sha" ] || return 1
  done <<< "$MANIFEST"
  return 0
}

if have_all; then
  echo "have  $DEST/$ABI (all four libraries match their pinned hashes)"
  exit 0
fi

tmp="$(mktemp -d)"
echo "fetch $URL"
curl -fL --retry 3 -o "$tmp/sherpa.tar.bz2" "$URL"
tar xjf "$tmp/sherpa.tar.bz2" -C "$tmp"
src="$(find "$tmp" -type d -name "$ABI" | head -1)"
[ -n "$src" ] || { echo "no $ABI in the tarball" >&2; exit 1; }

mkdir -p "$DEST/$ABI"
while read -r name size sha; do
  [ -z "$name" ] && continue
  cp "$src/$name" "$DEST/$ABI/$name"
  got="$(sha256sum "$DEST/$ABI/$name" | cut -d' ' -f1)"
  if [ "$got" != "$sha" ]; then
    echo "hash mismatch for $name: expected $sha, got $got" >&2
    exit 1
  fi
  echo "ok    $DEST/$ABI/$name ($size bytes)"
done <<< "$MANIFEST"

rm -rf "$tmp"
