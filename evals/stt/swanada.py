"""Swanada CTC models for the eval harness: one wrapper, used by bench.py and score_costa.py.

The model is a NeMo-style Conformer-CTC exported to ONNX: it takes `audio_signal`
(80 log-mel frames) and `length`, and returns `logits` over a 257-token SentencePiece
vocabulary. onnx-asr's own loader cannot take it directly because that loader expects
an output named `logprobs` and a `vocab.txt`, so this module builds the session itself
and uses onnx-asr only for its NeMo-compatible feature extractor.

    import swanada
    m = swanada.Swanada.create(language="te", model_dir="~/.drishti/models/swanada-te")
    r = m.transcribe(wave, sample_rate=16000)
    r.text, r.language

Weights and hashes are pinned in `src/drishti/voice/swanada.py`; this module only reads
them. It exists so that the numbers in RESULTS.md come out of one code path that a
fresh clone can run, instead of a module that was never committed.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np

MODEL_FILE = {"te": "swanada_te_ctc_int8.onnx", "hi": "swanada_hi_ctc_int8.onnx"}
VOCAB_FILE = {"te": "te_vocab.json", "hi": "hi_vocab.json"}
BLANK = 0


@dataclass
class Result:
    text: str
    language: str


class Swanada:
    def __init__(self, language: str, model_dir: str | Path, num_threads: int = 1):
        import onnxruntime as ort
        from onnx_asr.preprocessors.numpy_preprocessor import NemoPreprocessorNumpy

        if language not in MODEL_FILE:
            raise ValueError(f"no swanada model for {language!r}")
        home = Path(model_dir).expanduser()
        options = ort.SessionOptions()
        options.intra_op_num_threads = max(1, num_threads)
        options.log_severity_level = 3
        self.session = ort.InferenceSession(
            str(home / MODEL_FILE[language]), sess_options=options, providers=["CPUExecutionProvider"]
        )
        self.prep = NemoPreprocessorNumpy("nemo80")
        self.vocab = json.loads((home / VOCAB_FILE[language]).read_text(encoding="utf-8"))
        self.language = language

    @classmethod
    def create(cls, language: str = "te", model_dir: str | Path = "/tmp/models/swanada-te",
               num_threads: int = 1, tier: str = "studio") -> "Swanada":
        """`tier` is accepted and ignored: the shipped model is the studio int8 export."""
        return cls(language=language, model_dir=model_dir, num_threads=num_threads)

    def transcribe(self, wave, sample_rate: int = 16000) -> Result:
        w = np.asarray(wave, dtype=np.float32)
        if sample_rate != 16000 and len(w):
            at = np.arange(int(len(w) * 16000 / sample_rate)) * sample_rate / 16000
            w = np.interp(at, np.arange(len(w)), w).astype(np.float32)
        if len(w) < 1600:
            return Result("", self.language)
        feats, lens = self.prep(w[None, :], np.array([w.shape[0]], dtype=np.int64))
        (logits,) = self.session.run(["logits"], {"audio_signal": feats, "length": lens})
        ids = logits[0].argmax(-1)
        out, prev = [], -1
        for i in ids:
            if i != prev and i != BLANK:
                out.append(self.vocab[int(i)])
            prev = i
        return Result("".join(out).replace("\u2581", " ").strip(), self.language)
