#!/usr/bin/env bash
# Fetches the prebuilt sherpa-onnx Android JNI libraries (Apache-2.0) and puts
# them where Gradle expects them.
#
# Usage: tools/fetch_jni.sh app/src/main/jniLibs [version]
set -euo pipefail

DEST="${1:-app/src/main/jniLibs}"
VERSION="${2:-2.0.4}"
URL="https://github.com/k2-fsa/sherpa-onnx/releases/download/v${VERSION}/sherpa-onnx-v${VERSION}-android.tar.bz2"

tmp="$(mktemp -d)"
echo "fetch $URL"
curl -fL --retry 3 -o "$tmp/sherpa.tar.bz2" "$URL"
tar xjf "$tmp/sherpa.tar.bz2" -C "$tmp"
mkdir -p "$DEST"
# The tarball keeps the libraries per ABI; copy arm64 only by default to keep
# the APK small. Pass ABIS="arm64-v8a armeabi-v7a x86_64" to widen.
ABIS="${ABIS:-arm64-v8a}"
for abi in $ABIS; do
  src="$(find "$tmp" -type d -name "$abi" | head -1)"
  if [ -z "$src" ]; then
    echo "no $abi in the tarball" >&2
    exit 1
  fi
  mkdir -p "$DEST/$abi"
  cp -f "$src"/*.so "$DEST/$abi"/
done
rm -rf "$tmp"
du -sh "$DEST"
