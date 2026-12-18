"""Score one recogniser on the CoSTA clips, strictly and with script normalisation.

    python evals/stt/score_costa.py --engine swanada --swanada-dir ~/.drishti/models/swanada-te \
        --clips /tmp/costa --out /tmp/costa-swanada.jsonl

    python evals/stt/score_costa.py --engine whisper-small --clips /tmp/costa --out /tmp/costa-whisper.jsonl

Two numbers per clip, both published, neither replacing the other:

* strict - score.py's normalisation on both sides, compared as written. The CoSTA
  reference keeps English words in Latin script ("school", "order"); Swanada writes
  them in Telugu script ("స్కూల్", "ఆర్డర్"), so a word heard correctly is scored as
  a substitution.
* script-normalised - the reference's Latin-script tokens are transliterated into
  Telugu script with ITRANS (indic-transliteration) before scoring; the hypothesis is
  untouched. This separates hearing from spelling. It is an approximation: ITRANS
  renders English spellings the Sanskritic way, so it removes part of the mismatch,
  not all of it.

Audio is 8 kHz mono in CoSTA and is resampled to 16 kHz by linear interpolation, the
same way drishti/audio/local_speech.Model.transcribe does.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import time

import numpy as np

import score

try:
    from indic_transliteration import sanscript
    from indic_transliteration.sanscript import transliterate
except ImportError:  # strict-only runs still work
    transliterate = None


def read_wav(path: pathlib.Path, target: int = 16000):
    import struct

    raw = path.read_bytes()
    assert raw[:4] == b"RIFF" and raw[8:12] == b"WAVE", path
    i = raw.find(b"fmt ")
    tag, ch, rate, _b, _a, bits = struct.unpack("<HHIIHH", raw[i + 8:i + 24])
    j = raw.find(b"data")
    size = struct.unpack("<I", raw[j + 4:j + 8])[0]
    body = raw[j + 8:j + 8 + size]
    if tag == 3 and bits == 32:
        wave = np.frombuffer(body, dtype="<f4").astype(np.float32)
    elif tag == 1 and bits == 16:
        wave = np.frombuffer(body, dtype="<i2").astype(np.float32) / 32768
    else:
        raise SystemExit(f"{path}: unsupported wav tag={tag} bits={bits}")
    if ch > 1:
        wave = wave.reshape(-1, ch).mean(axis=1).astype(np.float32)
    if rate != target and len(wave):
        at = np.arange(int(len(wave) * target / rate)) * rate / target
        wave = np.interp(at, np.arange(len(wave)), wave).astype(np.float32)
    return wave


def script_normalise(text: str) -> str:
    if transliterate is None:
        return text
    out = []
    for tok in score.normalize(text).split():
        if any("a" <= c <= "z" for c in tok):
            out.append(transliterate(tok, sanscript.ITRANS, sanscript.TELUGU) or tok)
        else:
            out.append(tok)
    return " ".join(out)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", required=True, help="swanada | whisper-small")
    ap.add_argument("--clips", default="/tmp/costa")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--swanada-dir", default="/tmp/models/swanada-te")
    ap.add_argument("--threads", type=int, default=1)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    here = pathlib.Path(__file__).parent
    manifest = json.loads((here / "costa_manifest.json").read_text(encoding="utf-8"))
    items = manifest["clips"][: a.limit or None]
    clips = pathlib.Path(a.clips)

    if a.engine == "whisper-small":
        from faster_whisper import WhisperModel

        model = WhisperModel("small", device="cpu", compute_type="int8", cpu_threads=a.threads)

        def run(wave):
            segs, _ = model.transcribe(wave, language="te", beam_size=1, vad_filter=False,
                                       condition_on_previous_text=False)
            return "".join(s.text for s in segs).strip()
    elif a.engine == "swanada":
        import onnxruntime as ort
        from onnx_asr.preprocessors.numpy_preprocessor import NemoPreprocessorNumpy

        so = ort.SessionOptions()
        so.intra_op_num_threads = a.threads
        so.log_severity_level = 3
        d = pathlib.Path(a.swanada_dir)
        sess = ort.InferenceSession(str(d / "swanada_te_ctc_int8.onnx"), sess_options=so,
                                    providers=["CPUExecutionProvider"])
        prep = NemoPreprocessorNumpy("nemo80")
        vocab = json.loads((d / "te_vocab.json").read_text(encoding="utf-8"))

        def run(wave):
            w = np.asarray(wave, dtype=np.float32)[None, :]
            feats, lens = prep(w, np.array([w.shape[1]], dtype=np.int64))
            (logits,) = sess.run(["logits"], {"audio_signal": feats, "length": lens})
            ids = logits[0].argmax(-1)
            out, prev = [], -1
            for i in ids:
                if i != prev and i != 0:
                    out.append(vocab[int(i)])
                prev = i
            return "".join(out).replace("\u2581", " ").strip()
    else:
        raise SystemExit(f"unknown engine {a.engine}")

    # Corpus-level aggregation: every figure is a sum of edit distances over a sum of
    # reference units, with the same normalisation in the numerator and the denominator.
    # WER is weighted by reference words; CER is a corpus CER (character edits over
    # reference characters), not a mean of per-clip CERs. A reader of a corpus-level WER
    # assumes the same statistic beside it, so nothing here is averaged per clip.
    edits = dict(wer_strict=0.0, wer_sn=0.0, cer_strict=0.0, cer_sn=0.0)
    units = dict(words_strict=0, words_sn=0, chars_strict=0, chars_sn=0)
    rows = []
    t_all = time.perf_counter()
    for it in items:
        p = clips / it["file"]
        if not p.exists():
            raise SystemExit(f"missing {p}; run fetch_costa.py first")
        wave = read_wav(p)
        t0 = time.perf_counter()
        hyp = run(wave)
        ms = (time.perf_counter() - t0) * 1000
        ref = it["transcription"]
        ref_sn = script_normalise(ref)

        rw = score.normalize(ref).split()
        rsw = score.normalize(ref_sn).split()
        hw = score.normalize(hyp).split()
        rc = score.normalize(ref).replace(" ", "")
        rsc = score.normalize(ref_sn).replace(" ", "")
        hc = score.normalize(hyp).replace(" ", "")

        e = dict(wer_strict=score._edit(rw, hw), wer_sn=score._edit(rsw, hw),
                 cer_strict=score._edit(list(rc), list(hc)), cer_sn=score._edit(list(rsc), list(hc)))
        u = dict(words_strict=len(rw), words_sn=len(rsw), chars_strict=len(rc), chars_sn=len(rsc))
        for k in edits:
            edits[k] += e[k]
        for k in units:
            units[k] += u[k]

        rows.append(dict(
            id=it["file"], seconds=it["seconds"], ms=round(ms),
            rtf=round(ms / 1000 / it["seconds"], 3), ref=ref, hyp=hyp,
            # per-clip rates, for inspection only: the published figures are corpus-level
            wer_strict=round(e["wer_strict"] / len(rw), 4) if rw else None,
            wer_script_normalised=round(e["wer_sn"] / len(rsw), 4) if rsw else None,
            cer_strict=round(e["cer_strict"] / len(rc), 4) if rc else None,
            cer_script_normalised=round(e["cer_sn"] / len(rsc), 4) if rsc else None,
            ref_words=len(rw), ref_words_script_normalised=len(rsw),
            ref_chars=len(rc), ref_chars_script_normalised=len(rsc),
            english_share=it["english_share"]))
        with open(a.out, "a", encoding="utf-8") as f:
            f.write(json.dumps(rows[-1], ensure_ascii=False) + "\n")

    summary = dict(
        engine=a.engine, n=len(rows), audio_s=round(sum(r["seconds"] for r in rows), 1),
        wer_strict=round(edits["wer_strict"] / units["words_strict"], 4) if units["words_strict"] else None,
        wer_script_normalised=round(edits["wer_sn"] / units["words_sn"], 4) if units["words_sn"] else None,
        cer_strict=round(edits["cer_strict"] / units["chars_strict"], 4) if units["chars_strict"] else None,
        cer_script_normalised=round(edits["cer_sn"] / units["chars_sn"], 4) if units["chars_sn"] else None,
        reference_words=units["words_strict"], reference_words_script_normalised=units["words_sn"],
        reference_chars=units["chars_strict"], reference_chars_script_normalised=units["chars_sn"],
        rtf_mean=round(sum(r["rtf"] for r in rows) / len(rows), 3),
        wall_s=round(time.perf_counter() - t_all, 1),
        aggregation="corpus-level: sum of edits over sum of reference units for every figure")
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
