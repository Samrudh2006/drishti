# Metrics

Every number here is either measured with a link to its run, or the words "not measured". No row is
filled from memory, and no target is restated as a result.

Reference device: **none yet**. No phone has run this build, so every row that needs one says so.

| Metric | Value | How it would be measured |
|---|---|---|
| Task success per recipe | not measured | 20 runs per recipe on the reference phone, counted from the audit log |
| Verification honesty | not measured | of the runs reported done, how many were done when checked by hand |
| False aborts | not measured | runs stopped as failed where the task had worked |
| STT error rate per language | not measured | 50 utterances per language, transcribed by hand as reference |
| Latency p50/p95 per stage | not measured | `Timing` timestamps exported from the app |
| Battery, idle | not measured | 1 hour with the service on |
| Battery, 10 tasks | not measured | 1 hour with ten tasks run |
| Memory, RSS | not measured | with and without a model loaded |
| Cold start | not measured | 10 launches, measured to ready-to-listen |
| APK size | 9,874,797 bytes | `ls -l` on the debug APK built at commit `b48b431` |
| Unit tests | 84 passing | `gradle testDebugUnitTest` at commit `b48b431` |

## What is measured and can be quoted

- The unit test count and the APK size above; both come from the build itself.
- Model file sizes in `voiceagent/docs/MODELS.md`, measured by HTTP range request against the published files.
- Nothing about behaviour on a phone. Not one number.
