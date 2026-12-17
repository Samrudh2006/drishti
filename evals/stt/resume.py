"""Run one recogniser over the manifest's items, resumably, inside a time budget.

Each finished utterance is appended to --out as one JSON line, so a run killed by a
call limit loses nothing and the next run continues. --budget is seconds of work;
the current utterance is always finished before the loop stops.
"""
import argparse
import json
import os
import time

import wavread
import score

ap = argparse.ArgumentParser()
ap.add_argument("--engine", required=True)
ap.add_argument("--lang", required=True)
ap.add_argument("--limit", type=int, default=0)
ap.add_argument("--threads", type=int, default=1)
ap.add_argument("--budget", type=float, default=95.0)
ap.add_argument("--out", required=True)
ap.add_argument("--swanada-dir", default="/tmp/models/swanada-te")
a = ap.parse_args()

man = json.load(open("manifest.json"))
items = man["languages"][a.lang]["items"][: a.limit or None]
done = set()
if os.path.exists(a.out):
    for line in open(a.out):
        done.add(json.loads(line)["id"])
todo = [i for i in items if i["id"] not in done]
if not todo:
    print("all done:", len(done))
    raise SystemExit(0)

t0 = time.perf_counter()
if a.engine.startswith("whisper-small"):
    from faster_whisper import WhisperModel

    model = WhisperModel("small", device="cpu", compute_type="int8", cpu_threads=a.threads)

    def run(wave):
        lang = None if a.engine.endswith("detect") else a.lang.split("_")[0]
        segs, info = model.transcribe(
            wave, language=lang, beam_size=1, vad_filter=False, condition_on_previous_text=False
        )
        return (
            "".join(s.text for s in segs).strip(),
            getattr(info, "language", ""),
            getattr(info, "language_probability", 0.0),
        )
else:
    import swanada

    model = swanada.Swanada.create(
        language=a.lang.split("_")[0], model_dir=a.swanada_dir, num_threads=a.threads, tier="studio"
    )

    def run(wave):
        r = model.transcribe(wave, sample_rate=16000)
        return r.text.strip(), r.language, 0.0
load_s = time.perf_counter() - t0

n = 0
for it in todo:
    if time.perf_counter() - t0 > a.budget:
        break
    wave = wavread.read(it["file"])
    s = time.perf_counter()
    text, lang, prob = run(wave)
    ms = (time.perf_counter() - s) * 1000
    w, words = score.wer(it["transcription"], text)
    row = {
        "id": it["id"],
        "seconds": it["seconds"],
        "ms": round(ms),
        "rtf": round(ms / 1000 / it["seconds"], 2),
        "ref": it["transcription"],
        "hyp": text,
        "wer": round(w, 4),
        "cer": round(score.cer(it["transcription"], text), 4),
        "latin": round(score.script_share(text, 0x0041, 0x024F), 3),
        "telugu": round(score.script_share(text, 0x0C00, 0x0C7F), 3),
        "words": words,
        "lang": lang,
        "prob": round(prob, 3),
    }
    with open(a.out, "a") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    n += 1
    print(f"{it['id']} {it['seconds']:5.1f}s {ms / 1000:6.1f}s wer={w:.3f} {text[:60]}", flush=True)
print(f"done {n} this run, {len(done) + n}/{len(items)} total, load {load_s:.1f}s")
