"""What streaming costs and what it gets, measured on the same clips as batch.

Two questions, and this file answers both with a clock rather than an opinion:

* How long does a person wait? Time to the first partial transcript, and time
  from the end of speech to the final transcript.
* What does that cost? Compute seconds per audio second (RTF) for the streaming
  path, and word error rate against the reference - plus the batch path on the
  same audio, so "streaming is as good as batch" is a measurement and not an
  assumption.

The audio is the same pinned FLEURS subset `manifest.json` pins for the batch
numbers in `RESULTS.md`: 30 Telugu clips, each pinned by id, transcript and the
SHA-256 of its bytes. Streaming is fed the clip in 20 ms frames on the wall
clock, the way a microphone would deliver it, while a second thread keeps
decoding - so a machine that cannot keep up shows it as growing lag rather than
as a number nobody can see.

    python evals/stt/stream_bench.py --mode batch  --model /path/to/ct2 --out /tmp/batch.jsonl
    python evals/stt/stream_bench.py --mode stream --model /path/to/ct2 \
        --chunk 2.0 --out /tmp/stream-c2.jsonl

Every run appends one JSON line per clip, and a rerun skips clips already in the
file, so a slow model can be measured across several sittings (the same reason
`resume.py` exists). The summary is printed from the file, never from memory.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import statistics
import sys
import threading
import time
import wave

import numpy as np

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / "src"))

from score import normalize, wer  # noqa: E402  (same folder, one normalization)

FRAME_SECONDS = 0.02


def read_wav(path: pathlib.Path) -> np.ndarray:
    with wave.open(str(path)) as handle:
        if handle.getframerate() != 16000 or handle.getnchannels() != 1:
            raise SystemExit(f"{path}: expected 16 kHz mono, got {handle.getframerate()} Hz x{handle.getnchannels()}")
        return np.frombuffer(handle.readframes(handle.getnframes()), dtype="<i2").astype(np.float32) / 32768.0


def clips(manifest: pathlib.Path, audio_dir: pathlib.Path, language: str, limit: int, offset: int):
    """The pinned clips for one language. The manifest names FLEURS locales (`te_in`);
    the model takes the bare code (`te`), so a locale is matched on its prefix."""
    data = json.loads(manifest.read_text(encoding="utf-8"))
    if language not in data["languages"]:
        matches = [key for key in data["languages"] if key.split("_")[0] == language]
        if not matches:
            raise SystemExit(f"manifest has no clips for {language}: {sorted(data['languages'])}")
        language = matches[0]
    items = data["languages"][language]["items"]
    for item in items[offset:offset + limit]:
        path = audio_dir / pathlib.Path(item["file"]).name
        if not path.exists():
            raise SystemExit(f"missing clip {path}; run fetch_fleurs.py first")
        yield item, path


def batch_clip(model, audio: np.ndarray, language: str) -> tuple[str, float]:
    started = time.perf_counter()
    segments, _info = model.transcribe(
        audio,
        language=language,
        beam_size=1,
        temperature=0,
        condition_on_previous_text=False,
        vad_filter=False,
        without_timestamps=True,
    )
    text = " ".join(segment.text.strip() for segment in segments)
    return text.strip(), time.perf_counter() - started


def stream_clip(transcriber, audio: np.ndarray) -> dict:
    """Feed the clip at the speed it was spoken and record when text appeared.

    The producer thread only appends frames and their arrival times; the main
    thread hands whatever has arrived to the transcriber and decodes. Decoding
    never blocks audio arrival, which is the difference between measuring a
    streaming path and measuring a batch call with a timer in front of it.
    """
    arrived: list[tuple[np.ndarray, float]] = []
    finished = threading.Event()

    def producer() -> None:
        start = time.perf_counter()
        step = int(FRAME_SECONDS * 16000)
        for index in range(0, len(audio), step):
            due = start + (index / 16000.0)
            delay = due - time.perf_counter()
            if delay > 0:
                time.sleep(delay)
            arrived.append((audio[index:index + step], time.perf_counter()))
        finished.set()

    first_partial_at: float | None = None
    first_partial_text = ""
    partials = 0
    fed = 0
    stream_start = time.perf_counter()
    thread = threading.Thread(target=producer, daemon=True)
    thread.start()

    while True:
        done = finished.is_set()
        if done and fed >= len(arrived):
            break
        while fed < len(arrived):
            chunk, _at = arrived[fed]
            transcriber.push(chunk)
            fed += 1
        if transcriber.ready():
            partial = transcriber.decode()
            if partial is not None and partial.text.strip():
                partials += 1
                if first_partial_at is None:
                    first_partial_at = time.perf_counter() - stream_start
                    first_partial_text = partial.text
        elif done:
            break
        else:
            time.sleep(0.005)

    last_arrival = arrived[-1][1] if arrived else stream_start
    final = transcriber.finish()
    final_at = time.perf_counter()
    return {
        "text": final.text.strip(),
        "first_partial": first_partial_text,
        "ttft_seconds": first_partial_at,
        "final_latency_seconds": final_at - last_arrival,
        "wall_seconds": final_at - stream_start,
        "compute_seconds": final.decode_seconds,
        "partials": partials,
        "loops": final.loops,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["batch", "stream"], required=True)
    parser.add_argument("--model", required=True, help="CTranslate2 Whisper model directory")
    parser.add_argument("--language", default="te")
    parser.add_argument("--manifest", default=str(HERE / "manifest.json"))
    parser.add_argument("--audio", default="/tmp/fleurs/audio")
    parser.add_argument("--out", required=True, help="JSONL file to append to")
    parser.add_argument("--chunk", type=float, default=2.0, help="seconds of new audio per decode")

    parser.add_argument("--threads", type=int, default=1)
    parser.add_argument("--limit", type=int, default=30)
    parser.add_argument("--offset", type=int, default=0)
    args = parser.parse_args()

    out = pathlib.Path(args.out)
    done: set[str] = set()
    if out.exists():
        for line in out.read_text(encoding="utf-8").splitlines():
            if line.strip():
                done.add(json.loads(line)["clip"])

    model = None
    if args.mode == "batch":
        from faster_whisper import WhisperModel

        model = WhisperModel(args.model, device="cpu", compute_type="int8", cpu_threads=args.threads, num_workers=1)

    with out.open("a", encoding="utf-8") as handle:
        for item, path in clips(pathlib.Path(args.manifest), pathlib.Path(args.audio), args.language, args.limit, args.offset):
            clip = pathlib.Path(item["file"]).name
            if clip in done:
                continue
            audio = read_wav(path)
            seconds = len(audio) / 16000.0
            if args.mode == "batch":
                text, compute = batch_clip(model, audio, args.language)
                row = {
                    "mode": "batch",
                    "clip": clip,
                    "audio_seconds": seconds,
                    "text": text,
                    "compute_seconds": compute,
                    "final_latency_seconds": compute,
                    "ttft_seconds": None,
                    "partials": 0,
                }
            else:
                from drishti.audio.streaming_asr import StreamingConfig, StreamingTranscriber

                transcriber = StreamingTranscriber(
                    StreamingConfig(
                        model=args.model,
                        language=args.language,
                        chunk_seconds=args.chunk,
                        cpu_threads=args.threads,
                    )
                )
                row = stream_clip(transcriber, audio)
                row["mode"] = "stream"
                row["clip"] = clip
                row["audio_seconds"] = seconds
            row["chunk_seconds"] = args.chunk if args.mode == "stream" else None

            row["threads"] = args.threads
            row["model"] = args.model
            row["reference"] = item["transcription"]
            row["wer"], row["reference_words"] = wer(item["transcription"], row["text"])
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            handle.flush()
            print(f"{clip} audio={seconds:.1f}s compute={row['compute_seconds']:.1f}s "
                  f"wer={row['wer']:.3f} text={row['text'][:60]}", flush=True)

    summarise(out)
    return 0


def summarise(path: pathlib.Path) -> None:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not rows:
        print("no rows")
        return
    edits = sum(row["wer"] * row["reference_words"] for row in rows)
    words = sum(row["reference_words"] for row in rows)
    audio = sum(row["audio_seconds"] for row in rows)
    compute = sum(row["compute_seconds"] for row in rows)
    ttfts = [row["ttft_seconds"] for row in rows if row.get("ttft_seconds") is not None]
    finals = [row["final_latency_seconds"] for row in rows]
    print("\n--- summary ---")
    print(f"clips            {len(rows)}  ({audio:.1f} s of audio)")
    print(f"corpus WER       {edits / words:.4f}  over {words} reference words")
    print(f"RTF (compute)    {compute / audio:.2f}  ({compute:.1f} s compute / {audio:.1f} s audio)")
    if ttfts:
        print(f"time to first    median {statistics.median(ttfts):.2f} s  p90 {sorted(ttfts)[int(0.9 * (len(ttfts) - 1))]:.2f} s")
    print(f"end to final     median {statistics.median(finals):.2f} s  "
          f"p90 {sorted(finals)[int(0.9 * (len(finals) - 1))]:.2f} s")
    if rows[0]["mode"] == "stream":
        print(f"chunk            {rows[0]['chunk_seconds']} s, {rows[0]['threads']} thread(s)")


if __name__ == "__main__":
    raise SystemExit(main())
