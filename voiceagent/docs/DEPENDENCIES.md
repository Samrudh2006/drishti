# Dependencies

Every entry: what it is, its licence, and why it is here. Nothing is added without a line.

| Dependency | Version | Licence | Why |
|---|---|---|---|
| Kotlin standard library | 2.0.21 | Apache-2.0 | Language |
| AndroidX Activity Compose | 1.9.2 | Apache-2.0 | Compose entry point |
| Compose BOM / Material 3 | 2024.09.00 | Apache-2.0 | UI |
| Android Gradle Plugin | 8.5.2 | Apache-2.0 | Build |
| JUnit 4 | 4.13.2 | EPL-1.0 | JVM tests |
| android-json (Vaadin clean-room org.json) | 0.0.20131108.vaadin1 | Apache-2.0 | JVM tests of config parsing; android.jar only stubs org.json |
| AndroidX test (ext:junit, runner, core) | 1.2.1 / 1.6.2 / 1.6.1 | Apache-2.0 | Instrumented tests |
| sherpa-onnx Kotlin API (sources vendored) | master, 8 files | Apache-2.0 | ASR and VAD bindings |
| IndicConformer / Moonshine / Silero models | see docs/MODELS.md | MIT / MIT / MIT | Speech in |
| Coqui VITS (SYSPIN) Telugu voice | 58,015,926 bytes | CC BY 4.0 | Optional Telugu speech out; attribution required and shown where the voice is chosen |
| onnxruntime-android | 1.17.1 | MIT | **not in this build**: parked with the ONNX voice until the voice model has a host. 17 MB of native library for an unreachable path. |

Not present: no analytics, no crash reporter, no ads, no tracking, no paid API.
