# Models

No model weights are stored in this repository. The `.gitignore` excludes them, because a 58 MB
blob in history makes every clone pay for it and cannot be removed later without rewriting history.

## What is in the app today

Nothing. The APK carries no ASR model and no voice model. Speech in goes through the phone's own
recogniser (`PlatformRecognizer`), which needs no weights from us. Speech out goes through the
phone's own TTS engine (`Speaker`). Both are free and neither is a download.

## Candidates, with sizes measured on 21 Dec 2026

Sizes were measured with an HTTP range request against the published file, not taken from a page.

| Model | Files | Bytes | Licence | Status |
|---|---|---|---|---|
| IndicConformer Hindi int8 (`nemo_ctc`) | `model.int8.onnx`, `tokens.txt` | 137,507,239 | MIT (IndicConformer) | Public on Hugging Face; not in the app |
| Moonshine tiny English int8 | `preprocess.onnx`, `encode.int8.onnx`, `cached_decode.int8.onnx` (+ uncached decoder) | 6,800,738 + 18,249,187 + 45,264,830 | MIT (Moonshine) | Public on Hugging Face; not in the app |
| Silero VAD | `silero_vad.onnx` | 643,854 | MIT (Silero) | Public; not in the app |
| WeSpeaker ResNet34 LM (speaker embedding, for Voice ID) | `wespeaker_en_voxceleb_resnet34_LM.onnx` | 26,530,589 | Apache-2.0 (WeSpeaker) | Public in the sherpa-onnx release; not in the app |
| Coqui VITS (SYSPIN) Telugu voice | `coqui-te.fp16.onnx` | 58,015,926 | CC BY 4.0, attribution required | Not in the repository and not in the app; see below |

## Telugu speech in

There is no public ONNX Telugu ASR model as of 21 Dec 2026. The IndicConformer Hindi conversion
exists publicly; the Telugu equivalent does not, and the Hugging Face index carries only NeMo
`.nemo` checkpoints for Telugu, which need conversion before an ONNX runtime can load them. Until
that conversion exists, Telugu speech in is the phone's own recogniser, and the durable path is the
conversion recorded in `voiceagent/voice-module/docs/dolphin-finetune.md`.

## The Coqui voice

The coqui-te model directory under the app's assets **is not in this repository and will not be**.
The weights are excluded deliberately: they are not source, they are 58 MB, and they belong in a
release asset with a published sha256 if they ever ship. The voice is off by default; the phone's own TTS is
the voice this build speaks with. Anything that needs the model file has to fetch it and verify its
hash first.

## Hashes

A model that is fetched rather than bundled must carry a sha256 in the configuration and be verified
before use; `ModelDownload` refuses a file whose hash does not match and deletes it rather than
leaving a trap. The one hash recorded so far, for the Coqui voice, is
`ea891ca333ea715dad09ba6365bcb753da292254797ec1f56750432050cc2180`.
