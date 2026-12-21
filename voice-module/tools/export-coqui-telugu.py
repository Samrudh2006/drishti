#!/usr/bin/env python3
"""Export the CC-BY-4.0 Coqui Telugu VITS voice to ONNX, then quantise it.

Status: WORKS. The exported model runs in onnxruntime and produces Telugu audio
(114.2 MB fp32, 58.0 MB fp16). It is NOT yet loadable by sherpa-onnx - see
"The second gate" below.

Why this voice: it is the only open Telugu text-to-speech model whose licence
(CC-BY-4.0) allows shipping, and it is the faster of the two open voices that
run without a phone.

How the export works, because the obvious way does not
-------------------------------------------------------
The shipped artefact is a TorchScript archive whose forward contains a
control-flow branch, and the ONNX exporter cannot translate it:

    SymbolicValueError: Unsupported: ONNX export of transpose for tensor of
    unknown rank. [Caused by the value defined in (Tensor = onnx::If(...),
    scope: inference_model.Vits ... inference_model.py:1030)]

Tried and did not help: dynamo=True, the legacy exporter at opsets 11-17,
do_constant_folding=False, TrainingMode.EVAL, wrapping the ScriptModule in an
nn.Module, torch.jit.freeze, torch.jit.optimize_for_inference.

What works: rebuild the model in Python from the scripted module's
`state_dict()` and export a branch-free wrapper. The rebuilt model loads with
**0 missing and 0 unexpected keys**, and because the branches are now Python
`if`s on constants they fold at trace time instead of becoming `onnx::If`.

Quantisation, measured rather than assumed
------------------------------------------
- Dynamic int8 over MatMul/Gemm only: **no size saving at all** (114.6 MB) and
  no speed change. The bulk of this model is the convolutional HiFi-GAN
  decoder, and onnxruntime CPU has no ConvInteger kernel, so quantising Conv
  fails outright.
- fp16: **58.0 MB**, RTF 0.71 against fp32's 0.59 on one CPU thread, same audio
  length (2.61 s vs 2.60 s).
- Waveform correlation between formats is a misleading number here: VITS output
  decorrelates under tiny numeric changes because the duration predictor moves
  phoneme boundaries, so fp16 scores 0.16 correlation while sounding like the
  same sentence of the same length. Do not use correlation to judge this; listen.

The second gate
---------------
An ONNX file is not a sherpa-onnx VITS model. sherpa-onnx's VITS loader expects
its own input signature (input_ids + input_lengths + noise scales) and a
`tokens.txt`. This export takes `tokens` only and returns `[batch, 1, samples]`,
so making the phone load it means either wrapping it in that signature or
adding a branch to the app's EngineFactory for this layout. Exported is a file
that runs in Python; shippable is a file the phone loads and plays.

Usage:
    python3 tools/export-coqui-telugu.py --workdir /tmp/coqui-telugu --out coqui-te.onnx
    python3 tools/export-coqui-telugu.py --check     # also quantise and compare

Requirements: torch (CPU is enough), torchaudio, coqui-tts, torchcodec,
onnxruntime, onnx.
"""

import argparse
import os
import subprocess
import sys
import urllib.request

import torch  # noqa: E402  (needed at class-definition time for BranchFree)

REPO = "https://huggingface.co/SYSPIN/tts_vits_coquiai_TeluguMale/resolve/main"
FILES = ["te_male_vits_30hrs.pt", "chars.txt", "extra.py"]
SENTENCE = "నమస్కారం. మీరు చెప్పిన పని పూర్తయింది."


def fetch(workdir):
    os.makedirs(workdir, exist_ok=True)
    for name in FILES:
        target = os.path.join(workdir, name)
        if os.path.exists(target):
            print("have", target)
            continue
        print("fetch", name)
        urllib.request.urlretrieve(f"{REPO}/{name}", target)


def build(workdir):
    """Rebuild the Coqui Vits model in Python from the scripted weights."""
    import torch
    from TTS.tts.configs.vits_config import VitsConfig
    from TTS.tts.configs.shared_configs import CharactersConfig
    from TTS.tts.models.vits import Vits

    letters = open(os.path.join(workdir, "chars.txt")).read().strip("\n")
    scripted = torch.jit.load(os.path.join(workdir, "te_male_vits_30hrs.pt")).eval()

    config = VitsConfig()
    config.characters = CharactersConfig(
        characters_class="TTS.tts.models.vits.VitsCharacters",
        characters=letters,
        punctuations="!¡'(),-.:;¿? ",
        pad="<PAD>", eos="<EOS>", bos="<BOS>", blank="<BLNK>", phonemes=None,
    )
    model = Vits(config, ap=None).eval()
    missing, unexpected = model.load_state_dict(scripted.state_dict(), strict=False)
    if missing or unexpected:
        raise SystemExit(f"state_dict mismatch: {len(missing)} missing, {len(unexpected)} unexpected")
    return model, letters


def tokenize(workdir, letters, sentence):
    import numpy as np
    import torch
    sys.path.insert(0, workdir)
    from extra import TTSTokenizer, VitsConfig as Cfg, CharactersConfig as Chars, VitsCharacters

    config = Cfg(
        text_cleaner="multilingual_cleaners",
        characters=Chars(characters_class=VitsCharacters, pad="<PAD>", eos="<EOS>", bos="<BOS>",
                         blank="<BLNK>", characters=letters, punctuations="!¡'(),-.:;¿? ", phonemes=None),
    )
    tokenizer, _ = TTSTokenizer.init_from_config(config)
    ids = tokenizer.text_to_ids(sentence)
    return torch.from_numpy(np.array(ids)).unsqueeze(0)


class BranchFree(torch.nn.Module):
    """The wrapper that makes the export possible: no Python branches survive."""

    def __init__(self, model):
        super().__init__()
        self.model = model

    def forward(self, tokens):
        return self.model.inference(
            tokens,
            aux_input={"d_vector": None, "style_wav": None, "language_id": None, "speaker_id": None},
        )["model_outputs"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workdir", default="/tmp/coqui-telugu")
    ap.add_argument("--out", default="coqui-te.onnx")
    ap.add_argument("--sentence", default=SENTENCE)
    ap.add_argument("--check", action="store_true", help="also write fp16/int8 and compare")
    args = ap.parse_args()

    fetch(args.workdir)
    sys.path.insert(0, args.workdir)
    import torch
    torch.set_grad_enabled(False)

    model, letters = build(args.workdir)
    tokens = tokenize(args.workdir, letters, args.sentence)

    torch.onnx.export(
        BranchFree(model).eval(), (tokens,), args.out, opset_version=17, dynamo=False,
        input_names=["tokens"], output_names=["waveform"],
        dynamic_axes={"tokens": {0: "batch", 1: "tokens"},
                      "waveform": {0: "batch", 1: "channel", 2: "samples"}},
    )
    print(f"exported {args.out} ({os.path.getsize(args.out) / 1e6:.1f} MB)")
    if not args.check:
        return 0

    import numpy as np
    import onnx
    import onnxruntime as ort
    from onnxruntime.quantization import quantize_dynamic, QuantType
    from onnxruntime.transformers.float16 import convert_float_to_float16

    def synth(path, tag):
        session = ort.InferenceSession(path, providers=["CPUExecutionProvider"])
        audio = session.run(None, {"tokens": tokens.numpy()})[0].squeeze()
        import wave
        with wave.open(f"coqui-telugu-{tag}.wav", "w") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(22050)
            w.writeframes((np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes())
        print(f"{tag}: {len(audio) / 22050:.2f} s -> coqui-telugu-{tag}.wav")
        return audio

    fp32 = synth(args.out, "fp32")

    # fp16 is the size lever that works; dynamic int8 does not touch the
    # convolutional decoder, which is where this model's bytes are.
    fp16_path = args.out.replace(".onnx", ".fp16.onnx")
    onnx.save(convert_float_to_float16(onnx.load(args.out), keep_io_types=True), fp16_path)
    print(f"fp16 {os.path.getsize(fp16_path) / 1e6:.1f} MB")
    synth(fp16_path, "fp16")

    int8_path = args.out.replace(".onnx", ".int8.onnx")
    quantize_dynamic(args.out, int8_path, weight_type=QuantType.QInt8, op_types_to_quantize=["MatMul", "Gemm"])
    print(f"int8 {os.path.getsize(int8_path) / 1e6:.1f} MB (no Conv quantisation: no CPU kernel)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
