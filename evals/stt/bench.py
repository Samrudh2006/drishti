"""Measure one recogniser on the FLEURS subset in manifest.json. CPU only."""

import argparse
import json
import time

import wavread
import score

ap = argparse.ArgumentParser()
ap.add_argument("--engine", required=True, help="whisper-small | whisper-small-detect | swanada")
ap.add_argument("--lang", default="te")
ap.add_argument("--limit", type=int, default=0)
ap.add_argument("--swanada-dir", default="/tmp/models/swanada-te")
ap.add_argument("--threads", type=int, default=1)
ap.add_argument("--out", default="")
a = ap.parse_args()

man = json.load(open("manifest.json"))
items = man["languages"][a.lang]["items"][: a.limit or None]

load_t0 = time.perf_counter()
if a.engine.startswith("whisper-small"):
    from faster_whisper import WhisperModel
    model = WhisperModel("small", device="cpu", compute_type="int8", cpu_threads=a.threads)
    load_s = time.perf_counter() - load_t0

    def run(wave):
        lang = None if a.engine.endswith("detect") else a.lang.split("_")[0]
        segs, info = model.transcribe(wave, language=lang, beam_size=1, vad_filter=False,
                                      condition_on_previous_text=False)
        text = "".join(s.text for s in segs).strip()
        return text, getattr(info, "language", ""), getattr(info, "language_probability", 0.0)
elif a.engine == "swanada":
    import swanada
    model = swanada.Swanada.create(language=a.lang.split("_")[0], model_dir=a.swanada_dir,
                                   num_threads=a.threads, tier="studio")
    load_s = time.perf_counter() - load_t0

    def run(wave):
        r = model.transcribe(wave, sample_rate=16000)
        return r.text.strip(), r.language, 0.0
else:
    raise SystemExit(f"unknown engine {a.engine}")

rows, ref_words, errs, cerrs = [], 0, 0.0, 0.0
total_s = 0.0
for it in items:
    wave = wavread.read(it["file"])
    t0 = time.perf_counter()
    text, lang, prob = run(wave)
    ms = (time.perf_counter() - t0) * 1000
    w, n = score.wer(it["transcription"], text)
    c = score.cer(it["transcription"], text)
    rows.append({"id": it["id"], "seconds": it["seconds"], "ms": round(ms), "rtf": round(ms / 1000 / it["seconds"], 2),
                 "hyp": text, "ref": it["transcription"], "wer": round(w, 4), "cer": round(c, 4),
                 "latin": round(score.script_share(text, 0x0041, 0x024F), 3),
                 "telugu": round(score.script_share(text, 0x0C00, 0x0C7F), 3),
                 "lang": lang, "prob": round(prob, 3)})
    errs += w * n
    cerrs += c
    ref_words += n
    total_s += it["seconds"]
    print(f"{it['id']} {it['seconds']:5.1f}s {ms/1000:6.1f}s wer={w:.3f} {text[:70]}", flush=True)

out = {"engine": a.engine, "lang": a.lang, "n": len(rows), "audio_s": round(total_s, 1),
       "load_s": round(load_s, 2), "wer": round(errs / ref_words, 4) if ref_words else None,
       "cer": round(cerrs / len(rows), 4) if rows else None,
       "rtf_mean": round(sum(r["rtf"] for r in rows) / len(rows), 2) if rows else None,
       "ms_per_utterance_mean": round(sum(r["ms"] for r in rows) / len(rows)) if rows else None,
       "rows": rows}
print(json.dumps({k: v for k, v in out.items() if k != "rows"}, ensure_ascii=False))
if a.out:
    json.dump(out, open(a.out, "w"), ensure_ascii=False, indent=1)
