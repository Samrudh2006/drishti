#!/usr/bin/env bash
# Fetches the exact model files the voice config names, into the app's assets.
# Every file is pinned by sha256, so a silent upstream change fails loudly here
# instead of changing behaviour on a phone.
#
# Usage: tools/fetch_models.sh app/src/main/assets/voice
set -euo pipefail

DEST="${1:-app/src/main/assets/voice}"
mkdir -p "$DEST/indicconformer-te" "$DEST/moonshine"

# Hindi is not fetched here: it is a runtime download, see voice_config.json.
TELUGU="https://huggingface.co/csndhanasekar/sherpa-onnx-indicconformer-te-int8/resolve/main"
MOONSHINE="https://huggingface.co/csukuangfj/sherpa-onnx-moonshine-tiny-en-int8/resolve/main"
VAD="https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/silero_vad.onnx"

fetch() { # url, out, sha256
  local url="$1" out="$2" want="$3"
  if [ -f "$out" ] && [ "$(sha256sum "$out" | cut -d' ' -f1)" = "$want" ]; then
    echo "have  $out"
    return
  fi
  echo "fetch $out"
  curl -fL --retry 3 -o "$out.part" "$url"
  local got
  got="$(sha256sum "$out.part" | cut -d' ' -f1)"
  if [ "$got" != "$want" ]; then
    echo "sha256 mismatch for $out: got $got want $want" >&2
    rm -f "$out.part"
    exit 1
  fi
  mv "$out.part" "$out"
}

fetch "$TELUGU/model.int8.onnx" "$DEST/indicconformer-te/model.int8.onnx" 076cce7dfc7103d35776323c29cb13422be914d58018f625c08cbb0471683359
fetch "$TELUGU/tokens.txt"      "$DEST/indicconformer-te/tokens.txt"      02488cdcc1e893b392b1ba24f47508e7b7c64b117be249a0d09c5d8b65ecdfcb
fetch "$MOONSHINE/preprocess.onnx"      "$DEST/moonshine/preprocess.onnx"      f33addce61a143460fe753b5ee5b7db255e5140b5b779c065b94f6c83ff0bf4e
fetch "$MOONSHINE/encode.int8.onnx"     "$DEST/moonshine/encode.int8.onnx"     8774dfba578de027ec6595c2c654a0836434489bc963a0db124a7f181f571acb
fetch "$MOONSHINE/uncached_decode.int8.onnx" "$DEST/moonshine/uncached_decode.int8.onnx" 216737000dd5881a17aa043f6bbd286add33e4c3b0ae257153e2ec15438bdc41
fetch "$MOONSHINE/cached_decode.int8.onnx"   "$DEST/moonshine/cached_decode.int8.onnx"   2aff28bba6a03d8dcf5c9feac45462629bae37317442299f28115ad09da773f6
fetch "$MOONSHINE/tokens.txt"           "$DEST/moonshine/tokens.txt"           1165c2aeb9f72f457a83be2d459a09054f27490acd9b41bd43794dfd25e296ea
fetch "$VAD"                            "$DEST/silero_vad.onnx"                9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6

du -sh "$DEST"
