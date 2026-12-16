"""Bench-only hook for the served brain process (loaded through PYTHONPATH).

Two things, both off unless asked for by environment variable:

* DRISHTI_BENCH_DROP_IMAGES=1 drops image parts from the request body, so a
  text-only free model accepts it. The prompt text is untouched.
* DRISHTI_BENCH_TRACE=<path> appends one JSON line per model call: the exact
  system prompt (first call only), the per-message sizes, the model's raw
  reply, its token counts and timings. Private: it holds the prompt and the
  model's words, so it stays in the scratch folder.
"""

import asyncio
import json
import os
import time

TRACE = os.environ.get("DRISHTI_BENCH_TRACE")
TPM = int(os.environ.get("DRISHTI_BENCH_TPM") or 0)
RPM = int(os.environ.get("DRISHTI_BENCH_RPM") or 0)


class Pacer:
    """Keep requests under a free tier's per-minute ceilings, across processes.

    The brain has no backoff of its own: a 429 ends the task. This is a bench
    instrument, not product behaviour, so every wait is recorded and reported.
    State lives in a file so consecutive cases share one budget.
    """

    def __init__(self, tpm, rpm=0, path=""):
        self.tpm = tpm
        self.rpm = rpm
        self.path = path
        self.seen = []

    def _read(self):
        if not self.path:
            return []
        try:
            with open(self.path, encoding="utf-8") as fh:
                rows = json.load(fh)
        except (OSError, ValueError):
            return []
        now = time.time()
        return [row for row in rows if now - row[0] < 60]

    def _write(self, rows):
        if not self.path:
            return
        try:
            with open(self.path, "w", encoding="utf-8") as fh:
                json.dump(rows, fh)
        except OSError:
            pass

    async def wait(self, tokens):
        waited = 0.0
        while True:
            now = time.time()
            rows = self._read()
            if not self.path:
                rows = [row for row in self.seen if now - row[0] < 60]
            used = sum(row[1] for row in rows)
            too_many = self.rpm and len(rows) >= self.rpm
            too_much = self.tpm and used + tokens > self.tpm
            if not rows or not (too_many or too_much):
                rows.append([now, tokens])
                if self.path:
                    self._write(rows)
                else:
                    self.seen = rows
                return waited
            pause = max(0.5, 60 - (now - rows[0][0]) + 0.4)
            await asyncio.sleep(pause)
            waited += pause


PACER = Pacer(TPM, RPM, os.environ.get("DRISHTI_BENCH_RATE_FILE", ""))

try:
    from drishti.engine.provider import openai_compatible as oc

    if os.environ.get("DRISHTI_BENCH_DROP_IMAGES") == "1":
        _build = oc.build_payload

        def build_payload(model, messages, images, max_tokens):
            return _build(model, messages, (), max_tokens)

        oc.build_payload = build_payload

    if TRACE:
        _stream = oc.OpenAICompatibleProvider.stream
        _seen_system = {"prompt": None}

        async def stream(self, messages, *, images=(), tools=(), max_tokens=800):
            system = next((m.content for m in messages if getattr(m, "role", "") == "system"), "")
            rec = {
                "at": round(time.time(), 3),
                "model": self.name,
                "max_tokens": max_tokens,
                "images": len(images),
                "messages": [{"role": m.role, "chars": len(m.content or "")} for m in messages],
                "user": next((m.content for m in messages if getattr(m, "role", "") == "user"), ""),
            }
            if _seen_system["prompt"] != system:
                _seen_system["prompt"] = system
                rec["system"] = system
            estimated = sum(len(m.content or "") for m in messages) // 4 + 200 + 2400 * len(images)
            paced_ms = round((await PACER.wait(estimated)) * 1000, 1)
            rec["paced_ms"] = paced_ms
            parts = []
            started = time.monotonic()
            try:
                async for chunk in _stream(self, messages, images=images, tools=tools, max_tokens=max_tokens):
                    parts.append(chunk)
                    yield chunk
            except Exception as exc:
                rec["error"] = f"{type(exc).__name__}: {exc}"[:500]
                raise
            finally:
                timing = getattr(self, "timing", None)
                rec["reply"] = "".join(parts)
                rec["elapsed_ms"] = round((time.monotonic() - started) * 1000, 1)
                if timing is not None:
                    rec["ttft_ms"] = (
                        round((timing.first_token_at - timing.request_start) * 1000, 1)
                        if timing.first_token_at
                        else None
                    )
                    rec["input_tokens"] = timing.input_tokens
                    rec["output_tokens"] = timing.output_tokens
                with open(TRACE, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps(rec, default=str) + "\n")

        oc.OpenAICompatibleProvider.stream = stream
except Exception:  # a broken hook must not hide the real run
    pass
