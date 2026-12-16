# Real-model bench harness

Results stay private: reports, per-case traces and raw model replies go to a
scratch folder outside the repository and are never uploaded to CI, the website
or releases. No API key is ever written to disk or to a report; the brain reads
its key from the environment, the harness only passes the variable through, and
the recorded traces hold the prompt and the model's words, never a credential.

- `scripts/benchmark_real.py` runs `evals/desktop_tasks_v1.json` through the real
  brain with a real provider instead of the scripted one. The fixture, scoring and
  harness come from `scripts/benchmark_desktop.py` unchanged; this adds the
  provider, per-case traces, token counts and free-tier pacing.
- `scripts/screen_states.py` renders six synthetic screens, streams each as the
  client's frame and grades the planner's first actions against the control that
  does the job on that screen.
- `bench_hook/sitecustomize.py` is loaded into the served brain through
  `PYTHONPATH`: it drops image parts for a text-only model, records every model
  call, and paces requests to a free tier's tokens/requests-per-minute ceilings.
  A 429 ends a task in the brain, so the pacing is what makes a free-tier run
  measurable; each wait is recorded and reported, and is not product latency.
