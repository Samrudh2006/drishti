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

An ONNX Telugu model does exist and is public: `csndhanasekar/sherpa-onnx-indicconformer-te-int8` on
Hugging Face, `model.int8.onnx` **137,563,720 bytes** (sha256
`076cce7dfc7103d35776323c29cb13422be914d58018f625c08cbb0471683359`) and `tokens.txt` **2,963
bytes** (sha256 `02488cdcc1e893b392b1ba24f47508e7b7c64b117be249a0d09c5d8b65ecdfcb`), licence
**MIT**. It is AI4Bharat's IndicConformer converted to ONNX with a CTC decoder and a single-language
vocabulary, and it is the model this project's own fetch script downloads.

An earlier version of this document said no public Telugu ONNX model existed. That was wrong, and
the way it was wrong is worth recording: the model was named in this project's own
`voiceagent/voice-module/tools/fetch_models.sh` the whole time, and a search of the model hub by
name missed it because it is filed under a different author than the Hindi conversion. A document
that says "does not exist" while the project itself downloads the file is worse than no document,
because it stops the next person from looking. Read the scripts before declaring a gap.

Shape: a first-run download of 137.5 MB with the hash pinned, never a bundle. The phone's own
recogniser stays as the fallback for the first run and for a phone with no network. No accuracy
number of ours exists for it; the only measurement that would mean anything is one on a recording
from the reference phone, and there is no reference phone yet.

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
