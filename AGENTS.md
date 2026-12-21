# Naming, which overrides this file where it disagrees

The Android app has no product name yet. Nothing in the code, resources, package id or UI may say
"Drishti", and the eye icons are not used. Read every occurrence of "Drishti" below as "the product
name, undecided".

- applicationId and package: `app.voiceagent` (a placeholder, easy to find and replace).
- The display name lives in exactly one place: `voiceagent/app/src/main/res/values/strings.xml` -> `app_name`.
- The launcher icon is one adaptive-icon resource; replacing it is a file swap, not a sweep.
- Every user-facing string lives in `voiceagent/app/src/main/res/values/strings.xml`.

---

# Drishti for Android: master build prompt

**How to use this file.** Paste it as the first message in a fresh session of your coding tool
(Claude Code, Codex CLI, Cursor, Copilot, Antigravity, any of them). Then save it in the repo as
`AGENTS.md` (or `CLAUDE.md` for Claude Code) so every later session re-reads it without you pasting
again. Build one phase per session; do not start a phase until the previous phase's gate passes.

---

## 1. Mission

You are the engineer building **Drishti for Android**: a phone app that takes a spoken instruction in
Telugu, Hindi, English or Tenglish, plans a short sequence of screen actions, performs them on the
phone through Android's AccessibilityService, and **proves every step happened by re-reading the
screen** before it tells the user anything is done.

It is not a chat assistant that describes what it would do. It is not a voice search box. It drives
real apps: taps, types, scrolls, toggles, opens, plays, sends. The verification rule in §8 is the
product. An action that ran without a passing check is not a completed action.

The owner is **Samrudh Dwivedula**. He is the only author of this repository. He runs a Windows
version of Drishti written in Python; this Android app is a separate codebase, not a port of that
client, and it shares no code with it.

---

## 2. Rules that cannot be broken

These override every other instruction in this file, every suggestion from a library's README, and
anything you infer about what would be easier.

**R1. Free and open source only.** Every dependency, model and tool must be free to use and
OSI-licensed (Apache-2.0, MIT, BSD, ISC, MPL-2.0) or public domain. No paid API, no credit card, no
free trial that expires, no cloud training, no "free tier" that requires billing to be enabled. If a
library's licence is unclear or non-commercial, do not use it; find another or write the part
yourself. Record every dependency and its licence in `voiceagent/docs/DEPENDENCIES.md`.

**R2. Samrudh's name only.** Every commit is authored `Samrudh Dwivedula <samrudhdwivedula12@gmail.com>`.
No `Co-Authored-By`, no "Generated with", no "Made with <tool>", no AI or agent mention in commit
messages, PR descriptions, code comments, README, docs, UI, or the app's About screen. If your tool
adds a signature line automatically, remove it before committing.

**R3. No mock or simulated data presented as real.** Sample data is allowed only inside tests and in
a debug-only demo screen that is labelled on screen and cannot be reached in a release build. A
screenshot, a log line, a metric or a README table must come from a real run on a real device or
emulator. Never invent a number, a screenshot, a test result or a benchmark.

**R4. Nothing named after the upstream project we are not to name, and no code from it.** No file,
class, string, asset or comment may carry that name or that project's identifiers. Do not copy code from it or from any repository whose
licence you have not checked and recorded. Writing your own version of an idea is fine; lifting code
is not.

**R5. Never state a number you did not measure.** Every number in README, docs, release notes or UI
must be traceable to a run log committed under `metrics/runs/`. Write "not measured" where you have
not measured. A target in this document is a target, not a result.

**R6. Local by default.** With the phone in airplane mode the app must still: listen, transcribe,
plan, act on other apps, verify, and speak. Network is an opt-in mode for the optional network brain
(§9.4), never a requirement, and text only leaves the device if the user turns it on.

**R7. Confirm before anything irreversible or outward-facing.** Sending a message, calling, deleting,
posting, sharing, purchasing, accepting terms, changing a password or uninstalling always stops for an
explicit confirmation that names the target and the consequence. Default on timeout is cancel.

**R8. Never claim done on a failed check.** If verification contradicts the expectation, the task
stops and reports the step and what it saw. If verification cannot read the screen, the task stops and
asks. There is no "probably worked".

---

## 3. What v1 is, and what it is not

### 3.1 In v1

1. **Push-to-talk and tap-to-talk.** Tap the floating bubble (or the quick-settings tile) → pill goes
   LISTEN → speak → it stops on silence → transcript appears → plan → act.
2. **Five working recipes, each verified end to end** (§15, phase 7):
   - *Play a song on YouTube Music*: search, tap the result, verify the now-playing title.
   - *Send a WhatsApp message to a named contact*: open the chat, type, **confirm**, send, verify the
     bubble is in the thread.
   - *Set an alarm for a time*: open Clock, add, set, verify the alarm row reads the time and is on.
   - *Set a timer for N minutes*: same app, verify the countdown is running.
   - *What is on my screen?*: read the screen, summarise it in the user's language, speak it. Read
     only, no actions.
3. **Four languages**: Telugu, Hindi, English, Tenglish. Speech in, speech out, with the reply in the
   language that was spoken.
4. **Verified execution** for every step, per §8.
5. **The pill** with the seven states, using Samrudh's own eye icons.
6. **A confirmation gate** that names the consequence before any irreversible action.
7. **An on-device audit log** of what it heard, what it did, what it saw, and the verdict of each step.
8. **A permissions flow** a non-technical person can follow, including Android's restricted-settings
   step and per-OEM battery advice.
9. **A measurement harness** that produces the numbers in §16 on demand.

### 3.2 Explicitly not in v1

Always-on wake word ("Hey Drishti") · multi-app plans spanning three or more apps · payments, banking
apps, or anything that spends money · any action inside a password field or an OTP screen · his own
TTS voice model on device · cloud brain on by default · camera · image or video generation · learning
from past mistakes · Play Store distribution (see §11.5) · iOS · a desktop companion mode.

Anything not listed in 3.1 is out of scope until v1 ships and its numbers exist.

---

## 4. Stack

Kotlin + Jetpack Compose + Material 3, built in Android Studio. Android only. No Flutter, no React
Native, no WebView shell.

| Concern | Choice | Why |
|---|---|---|
| Language / UI | Kotlin, Jetpack Compose, Material 3 | Samrudh's stated stack for his own apps |
| minSdk / target | minSdk 29 (Android 10), target the current stable API | Screenshot and gesture APIs are stable from API 30; 29 keeps a sane floor |
| Async | Kotlin coroutines + Flow | |
| Serialisation | kotlinx.serialization | The step contract is JSON; keep it typed |
| Storage | Room (task runs, step logs, utterances) + DataStore (settings) | |
| Secrets | Android Keystore-wrapped store for the optional API key | |
| STT + VAD | **sherpa-onnx** (Apache-2.0) AAR: Whisper non-streaming + Silero VAD | One dependency, no NDK build, runs Samrudh's own fine-tune |
| LLM | **llama.cpp** (MIT) Android build + GGUF models | Qwen2.5-0.5B-Instruct default, 1.5B optional |
| TTS | Android `TextToSpeech`, system engine | Free, offline, supports Telugu where the engine has it |
| Tests | JUnit4 + kotlin.test + coroutines-test; a debug-only `:testapp` module for instrumented runs | |
| Lint | ktlint + Android Lint in CI | |
| CI | GitHub Actions: `./gradlew test assembleDebug lint` on ubuntu; emulator job for instrumented tests | |

Do not add a dependency that is not in `voiceagent/docs/DEPENDENCIES.md` with its licence and why it is there.

**Model files are not in git.** They are downloaded on first run from a GitHub release asset in
Samrudh's own repository, verified by SHA-256, with a progress screen and a resume. Record the exact
file names, sizes and hashes in `voiceagent/docs/MODELS.md`.

---

## 5. Repository layout

```
drishti-android/
├── AGENTS.md                     # this file, kept current
├── README.md
├── settings.gradle.kts
├── build.gradle.kts
├── gradle/libs.versions.toml
├── app/
│   ├── src/main/AndroidManifest.xml
│   ├── src/main/res/xml/accessibility_service_config.xml
│   └── src/main/java/com/samrudh/drishti/
│       ├── DrishtiApp.kt              # application, AppGraph (manual DI)
│       ├── ui/
│       │   ├── pill/                  # floating pill, 7 states, confirm sheet
│       │   ├── onboarding/            # permission flow, model download
│       │   ├── settings/              # trigger, language, brain mode, privacy
│       │   └── log/                   # run list, step detail, export
│       ├── service/
│       │   ├── DrishtiAccessibilityService.kt
│       │   ├── ForegroundRunner.kt    # mic foreground service
│       │   └── EventBus.kt            # accessibility events → flows
│       ├── screen/
│       │   ├── UiNode.kt              # the plain model everything works on
│       │   ├── Snapshot.kt            # builder, pruning, refs, seq numbers
│       │   └── SnapshotReader.kt      # AccessibilityNodeInfo → UiNode
│       ├── agent/
│       │   ├── Plan.kt                # Step, Expect, Action data classes
│       │   ├── Planner.kt             # recipe router + LLM planner
│       │   ├── Executor.kt            # dispatch, settle, verify, retry
│       │   ├── Verifier.kt            # predicate evaluation
│       │   └── Recipes.kt             # the five v1 recipes as plans
│       ├── brain/
│       │   ├── Brain.kt               # interface
│       │   ├── RecipeBrain.kt
│       │   ├── LocalLlmBrain.kt       # llama.cpp JNI
│       │   ├── Prompts.kt
│       │   └── SchemaRepair.kt
│       ├── voice/
│       │   ├── AudioCapture.kt        # 16 kHz mono PCM
│       │   ├── Vad.kt                 # silero
│       │   ├── Stt.kt                 # sherpa-onnx whisper
│       │   ├── LanguageRouter.kt      # te / hi / en / tenglish
│       │   ├── Normalizer.kt          # Tenglish lexicon + transliteration
│       │   └── Speaker.kt             # TextToSpeech
│       ├── data/
│       │   ├── Db.kt, RunDao.kt, Entities.kt
│       │   ├── SettingsStore.kt
│       │   └── Redactor.kt
│       └── metrics/
│           ├── Timing.kt
│           └── Benchmark.kt
├── app/src/test/                      # JVM: planner, verifier, pruning, router, redactor
├── app/src/androidTest/               # instrumented against :testapp
├── testapp/                           # debug-only app with known ids to drive
├── docs/
│   ├── ARCHITECTURE.md
│   ├── VERIFICATION.md
│   ├── PERMISSIONS.md
│   ├── MODELS.md
│   ├── DEPENDENCIES.md
│   └── METRICS.md
└── metrics/runs/                      # one markdown file per measurement run
```

---

## 6. Architecture, and the one decision that makes it testable

The agent never works on `AccessibilityNodeInfo`. It works on a plain Kotlin model, `UiNode`,
produced by `SnapshotReader`. Everything downstream, pruning, planning, action resolution,
verification, is pure functions over `UiNode`. That means 90% of the agent is unit-testable on the
JVM without a device, and it means an accessibility quirk on one OEM is a bug in one file.

```
mic → Vad → Stt → LanguageRouter → Normalizer → transcript
                                                   │
                                          Brain (recipe first, LLM second)
                                                   │
                                                 Plan
                                                   │
    UiNode tree ◄── SnapshotReader ◄── AccessibilityService
         │                                            ▲
         └──► Executor ── action ────────────────────┘
                │
                └──► Verifier (fresh snapshot, predicate) ──► VERIFIED / CONTRADICTED / UNKNOWN
                                                   │
                                              Speaker + pill state + log
```

`UiNode`:

```kotlin
@Serializable
data class UiNode(
    val ref: String,            // stable within one snapshot: "0/2/1", plus viewId when present
    val role: String,           // "button" | "edit" | "text" | "switch" | "list" | "image" | "window" ...
    val text: String?,          // node.text, or contentDescription when text is null
    val hint: String?,
    val viewId: String?,        // e.g. "com.whatsapp:id/send"
    val packageName: String,
    val bounds: RectI,
    val clickable: Boolean,
    val editable: Boolean,
    val scrollable: Boolean,
    val checkable: Boolean,
    val checked: Boolean,
    val enabled: Boolean,
    val visible: Boolean,
    val children: List<UiNode> = emptyList(),
)
```

Rules for the builder:
- Drop nodes where `!isVisibleToUser`.
- **Drop the text of any node with `isPassword == true`; keep the node as `role="edit", text="[redacted]"`.**
  This is a hard rule, not a setting.
- Keep: interactive nodes (clickable/editable/scrollable/checkable), text-bearing nodes, and their
  ancestors up to the window root. Drop pure layout containers with no text and no interactive
  descendant.
- Cap at 400 nodes and 60 KB serialised; if over, keep interactive nodes first, then text nodes by
  screen order, and set `truncated = true` on the snapshot so the planner knows.
- Every snapshot carries `seq: Long` (monotonic) and `takenAtMs: Long`. Nothing downstream may use a
  snapshot whose `takenAtMs` is not strictly greater than the moment its action was dispatched.

---

## 7. The step contract

A plan is a list of steps. A step without a checkable expectation is not allowed to exist.

```kotlin
@Serializable
data class Plan(
    val goal: String,               // the user's request, normalised
    val language: String,           // "te" | "hi" | "en" | "teng"
    val packageHint: String?,       // expected foreground package, when known
    val steps: List<Step>,
    val source: String,             // "recipe:<id>" or "llm"
)

@Serializable
data class Step(
    val id: Int,
    val say: String? = null,        // spoken before acting, in the user's language
    val action: Action,
    val expect: Expect,             // REQUIRED. No default. No null.
    val irreversible: Boolean = false,
    val timeoutMs: Long = 4_000,
)

@Serializable
sealed class Action {
    data class Click(val target: Target) : Action()
    data class SetText(val target: Target, val text: String) : Action()
    data class Scroll(val target: Target?, val direction: String) : Action()  // "forward" | "backward"
    data class Global(val name: String) : Action()      // "back" | "home" | "recents" | "notifications"
    data class Launch(val packageName: String) : Action()
    data class TapPoint(val x: Int, val y: Int) : Action()  // last resort, always verified
    data class WaitFor(val expect: Expect) : Action()        // no input, just settle and check
}

@Serializable
data class Target(
    val ref: String?,               // preferred: node ref from the current snapshot
    val viewId: String? = null,
    val text: String? = null,       // exact or fuzzy per matchMode
    val matchMode: String = "exact",// "exact" | "contains" | "fuzzy"
    val index: Int = 0,             // when several match, which one, in screen order
)

@Serializable
sealed class Expect {
    data class TextPresent(val value: String, val mode: String = "contains") : Expect()
    data class TextAbsent(val value: String) : Expect()
    data class FieldValue(val target: Target, val value: String) : Expect()
    data class ToggleState(val target: Target, val on: Boolean) : Expect()
    data class PackageIs(val packageName: String) : Expect()
    data class CountAtLeast(val target: Target, val n: Int) : Expect()
    data class ScreenChanged(val fromSeq: Long) : Expect()
}
```

JSON form (what the LLM must produce, and what the log stores):

```json
{
  "goal": "play Kesariya on YouTube Music",
  "language": "te",
  "packageHint": "com.google.android.apps.youtube.music",
  "source": "recipe:play_song",
  "steps": [
    {"id": 1, "action": {"type": "launch", "packageName": "com.google.android.apps.youtube.music"},
     "expect": {"type": "package_is", "packageName": "com.google.android.apps.youtube.music"}},
    {"id": 2, "action": {"type": "click", "target": {"text": "Search", "matchMode": "contains"}},
     "expect": {"type": "text_present", "value": "Search"}},
    {"id": 3, "action": {"type": "set_text", "target": {"viewId": "*:id/search_edit_text"}, "text": "Kesariya"},
     "expect": {"type": "field_value", "target": {"viewId": "*:id/search_edit_text"}, "value": "Kesariya"}},
    {"id": 4, "action": {"type": "click", "target": {"text": "Kesariya", "matchMode": "fuzzy"}},
     "expect": {"type": "text_present", "value": "Kesariya", "mode": "fuzzy"}}
  ]
}
```

---

## 8. Executor and verifier: the part that must be right

This is where the Windows build lost days, and the fix is the same rule here: **the check must look at
the screen again, never at what the app remembers.**

1. **Pre-action guard.** Before step 1 and before every step, read the foreground package. If the plan
   declared `packageHint` and it does not match, do not act: re-plan once with the current screen, and
   if it still does not match, stop with `UNKNOWN` and say which app was in front.
2. **Resolve the target against the current snapshot.** `ref` first, then `viewId`, then `text` with
   the given match mode, then `index`. If the target resolves to nothing, the step fails as
   `CONTRADICTED` with `reason = "target_not_found"`, do not guess coordinates.
3. **Dispatch** the action and record `dispatchedAtMs`.
4. **Settle, do not sleep.** Wait for the accessibility event stream to go quiet for 250 ms
   (`TYPE_WINDOW_CONTENT_CHANGED`, `TYPE_WINDOW_STATE_CHANGED`, `TYPE_VIEW_SCROLLED`), *or* exit early
   the moment the step's `expect` evaluates true on a fresh snapshot, *or* hit `timeoutMs`.
   A `delay(2000)` used as a wait for another app's state is a bug in review.
5. **Re-read, then evaluate once.** Take a new snapshot; assert `snapshot.takenAtMs > dispatchedAtMs`
   and `snapshot.seq > dispatchSeq`. Evaluate the predicate exactly once.
6. **Verdict.**
   - `VERIFIED` → next step.
   - `CONTRADICTED` → one fallback attempt, in this order: click the nearest clickable ancestor;
     `ACTION_SET_TEXT` after `ACTION_FOCUS` for fields; a coordinate tap at the resolved bounds centre;
     the global action if the step is a navigation. Each attempt is dispatched and **verified again**
     the same way. If the fallback also fails, abort the task.
   - `UNKNOWN` → the screen could not be read (secure window, empty tree, app crashed). Take a
     screenshot, keep it as the failure evidence, stop, and ask.
7. **Abort semantics.** A failed step ends the task. Never continue past a failed step, and never
   report a later step's success as the task's success.
8. **The final answer names its evidence.** "Playing Kesariya on YouTube Music, the now-playing bar
   shows it" is acceptable. "Done" is not.

Evidence recorded per step: action JSON, expect JSON, verdict, the observed text that decided it, the
screenshot on failure, and the timings. This is what the audit log shows and what you debug from.

---

## 9. The brain

Two paths, in this order, always.

### 9.1 Recipe path (must hit most of the time)

A recipe is a hand-written plan with slots, plus a matcher. The matcher is deterministic: normalised
tokens, keyword sets per language including Tenglish variants, and slot extractors (time, duration,
contact name, song title, app name). If the matcher's confidence is above threshold, the recipe
produces the plan directly, no LLM, no latency, no malformed JSON. The five v1 recipes are recipes.

Recipes must be data, not code paths scattered through the app: one `Recipe` interface, one file per
recipe, one unit test per recipe with at least ten phrasings per language.

### 9.2 LLM path (only when no recipe matches)

A small on-device model fills a strict schema. It never writes prose that drives the UI.

- Model: Qwen2.5-0.5B-Instruct Q4_K_M by default (~400 MB), Qwen2.5-1.5B-Instruct Q4_K_M optional
  (~1.1 GB) behind a setting.
- Output budget: **max 220 tokens.** If the plan needs more, the request is too big for v1, refuse it
  with a spoken sentence rather than a half-plan.
- The prompt gives: the goal, the language, the current screen's pruned `UiNode` list (refs, role,
  text, viewId, clickable/editable), the five recipe names, and the JSON schema. It must answer with
  JSON only.
- Parse → validate every step (targets exist in the snapshot, expect is one of the allowed types,
  every irreversible action flagged) → if invalid, one repair round that shows the model its own
  error and the schema → if still invalid, stop and say it could not plan this.
- Load the model lazily, unload after 60 s idle, and never load it while a task is running.

### 9.3 The "what is on my screen" path

No actions. The snapshot (plus a downscaled screenshot only if the tree is empty) goes to the model
with a summarise prompt, capped at 120 tokens out, streamed to TTS sentence by sentence so speech
starts before the model finishes.

### 9.4 Optional network brain, off by default

One interface, `Brain`, three implementations. The network implementation speaks the OpenAI-compatible
chat-completions shape so Samrudh can point it at any endpoint he chooses (his own Groq free tier, or
an Ollama on his laptop). Rules: off by default; the setting names the endpoint and shows a warning;
only text leaves the phone, never screenshots, never the full node tree unless the user enables it;
the pill shows a distinct state while a network call is in flight; failure falls back to the local
brain, never to a stall. The `offline` build flavour has no `INTERNET` permission at all, so the claim
is checkable.

---

## 10. The voice pipeline

### 10.1 Capture and endpointing

16 kHz mono PCM, 20 ms frames, from `AudioRecord` inside a `microphone` foreground service. Silero VAD
gates the stream: speech starts after 3 consecutive voiced frames, ends after 700 ms of silence, hard
cap 12 s per utterance. No barge-in in v1. Nothing is written to disk unless the user turns on
"keep audio" (off by default).

### 10.2 Speech to text

sherpa-onnx with Samrudh's own Whisper-small Telugu fine-tune, exported to ONNX int8, four threads.
Fallbacks, in order: (a) the same model with `language=te|hi|en` forced, (b) `SpeechRecognizer`'s
on-device recogniser for English only where it exists (`isOnDeviceRecognitionAvailable`), (c) a clear
spoken error. Never a silent empty transcript.

### 10.3 Language routing, including Tenglish

- Detect script on the transcript: Telugu script → `te`; Devanagari → `hi`; Latin → English **or**
  Tenglish, decided by lexicon hit rate.
- Keep a `Normalizer` with a Tenglish lexicon (start with ~200 high-frequency words: `cheyyi`, `pettu`,
  `open`, `pampinchu`, `chudu`, `next`, `konchem`, …) and map Latin transliterations and Telugu script
  to the same canonical tokens, so one intent matcher serves all four inputs.
- Entity names are the weak point. Contact names and song titles go through fuzzy matching against the
  phone's contacts and the app's search suggestions: normalise, then accept a candidate at edit
  distance ≤ 2 or token overlap ≥ 0.7; if two or more candidates pass, ask which one and show the top
  three on screen. Never send a message to a guessed contact.
- Samrudh's own STT number on FLEURS Telugu is roughly **0.50 WER/CER**, a research metric on read
  speech. Expect one word in three or four to be wrong on real commands. The design must survive that:
  short commands, fuzzy entities, a confirm step, and a visible transcript before acting. Measure the
  real number on his own 50 utterances (§16) before claiming anything about accuracy.

### 10.4 Speech out

`TextToSpeech` with the system engine. Check `isLanguageAvailable(Locale("te","IN"))` at startup; if a
language is missing, say so once in onboarding rather than silently speaking English. Speak short
confirmations ("Sending to Amma"), never the whole plan. Samrudh's own TTS is not in v1: indic-parler-tts
does not fit a phone, and a server voice is a v2 decision, not an assumption.

### 10.5 Latency targets to measure, not to claim

| Stage | Target p50 | Target p95 |
|---|---|---|
| tap → listening | 150 ms | 300 ms |
| end of speech → transcript (5 s utterance) | 1.2 s | 2.5 s |
| transcript → plan (recipe hit) | 100 ms | 250 ms |
| transcript → plan (LLM) | 2.5 s | 5 s |
| action → verdict | 700 ms | 1.5 s |
| "play a song", whole task | 8 s | 14 s |

If a target is missed on the reference phone, write the measured number in `voiceagent/docs/METRICS.md` and say
what is slow. Do not adjust the target to match the result.

---

## 11. The AccessibilityService

### 11.1 Manifest and service config

```xml
<uses-permission android:name="android.permission.RECORD_AUDIO" />
<uses-permission android:name="android.permission.POST_NOTIFICATIONS" />
<uses-permission android:name="android.permission.FOREGROUND_SERVICE" />
<uses-permission android:name="android.permission.FOREGROUND_SERVICE_MICROPHONE" />
<uses-permission android:name="android.permission.REQUEST_IGNORE_BATTERY_OPTIMIZATIONS" />

<queries>
    <intent>
        <action android:name="android.intent.action.MAIN" />
        <category android:name="android.intent.category.LAUNCHER" />
    </intent>
</queries>

<service
    android:name=".service.DrishtiAccessibilityService"
    android:exported="false"
    android:label="@string/service_label"
    android:permission="android.permission.BIND_ACCESSIBILITY_SERVICE">
    <intent-filter>
        <action android:name="android.accessibilityservice.AccessibilityService" />
    </intent-filter>
    <meta-data android:name="android.accessibilityservice"
        android:resource="@xml/accessibility_service_config" />
</service>
```

```xml
<!-- res/xml/accessibility_service_config.xml -->
<accessibility-service xmlns:android="http://schemas.android.com/apk/res/android"
    android:accessibilityEventTypes="typeWindowStateChanged|typeWindowContentChanged|typeViewScrolled|typeViewClicked|typeViewFocused"
    android:accessibilityFeedbackType="feedbackGeneric"
    android:accessibilityFlags="flagDefault|flagRetrieveInteractiveWindows|flagReportViewIds|flagIncludeNotImportantViews"
    android:canPerformGestures="true"
    android:canRetrieveWindowContent="true"
    android:canTakeScreenshot="true"
    android:notificationTimeout="100"
    android:description="@string/accessibility_description"
    android:isAccessibilityTool="false" />
```

`isAccessibilityTool="false"` is honest, Drishti is not a disability aid, it is a general automation
tool, and it is what makes Android 14+ show the user a privacy warning. Do not set it to `true` to
avoid the warning.

Use `<queries>` rather than `QUERY_ALL_PACKAGES`; it is enough to resolve launchable apps by name.

### 11.2 Reading the screen

- Prefer `rootInActiveWindow`. If it is null (secure window, or the app is in a transition), fall back
  to the topmost window from `windows`, and if that is also unreadable return `UNKNOWN`, never an empty
  tree that looks like a blank screen.
- Call `refresh()` on the root before reading a subtree; stale nodes throw or return stale text.
- Read `packageName`, `className`, `viewIdResourceName`, `text`, `contentDescription`, `hintText`,
  `isClickable`, `isEditable`, `isScrollable`, `isCheckable`, `isChecked`, `isEnabled`,
  `isVisibleToUser`, `isPassword`, and `getBoundsInScreen`.
- Map `className` to `role`: `android.widget.Button` → button, `android.widget.EditText` → edit,
  `android.widget.Switch` / `CheckBox` → switch, `androidx.recyclerview...` → list, etc. Keep the raw
  class name in `hint` so an unmapped role is still debuggable.
- Never touch the clipboard. Never read `AccessibilityNodeInfo.text` of a password node.

### 11.3 Acting

| Intent | API |
|---|---|
| Click a control | `node.performAction(ACTION_CLICK)`; if the node is not clickable, climb to the nearest clickable ancestor and click that |
| Type | `ACTION_FOCUS`, then `ACTION_SET_TEXT` with `ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE`; verify with a re-read of the field's text |
| Scroll | `ACTION_SCROLL_FORWARD` / `ACTION_SCROLL_BACKWARD` on the scrollable node, or a swipe gesture if the node does not accept it |
| Back / Home / Recents / Shade | `performGlobalAction(GLOBAL_ACTION_BACK / HOME / RECENTS / NOTIFICATIONS)` |
| Open an app | `packageManager.getLaunchIntentForPackage(pkg)` with `FLAG_ACTIVITY_NEW_TASK`; if null, search the launcher by name |
| Coordinate tap (last resort) | `dispatchGesture` with a 1-point path, 60 ms duration, at the centre of the resolved bounds |
| Screenshot (evidence, and the empty-tree fallback) | `takeScreenshot(Display.DEFAULT_DISPLAY, executor, callback)`, API 30+; downscale to 720 px longest side, JPEG 70 |

`performAction` returning `true` means the request was accepted, **not** that the UI changed. Only the
verifier decides whether it worked.

### 11.4 Event handling

`onAccessibilityEvent` must return in single-digit milliseconds: copy the event type, package and
timestamp into a flow and do the work on a coroutine. The event stream is used for two things only, 
the settle detector and the foreground-package guard.

### 11.5 Distribution, and the store that will not take it

Google Play's policy restricts the Accessibility API to apps whose purpose is helping users with
disabilities; an app that drives other apps for convenience does not qualify. Do not plan around the
Play Store. Ship a signed APK on GitHub Releases, and consider F-Droid later. Say this plainly in the
README so nobody is surprised, and make the install guide cover the restricted-settings step below.

---

## 12. The permission flow for a person who is not technical

Five steps, each with one action and one explanation. The app must be usable by someone who has never
opened Settings before, and it must never ask for something it does not use.

1. **Microphone**, runtime permission, asked at the moment of the first tap, with the reason on screen
   ("to hear your instruction").
2. **Notifications**, runtime permission on Android 13+, needed for the foreground-service
   notification that keeps listening alive.
3. **Accessibility**, `Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)`, with an in-app illustration of
   the path: *Downloaded apps → Drishti → Use Drishti → Allow*. On return, check
   `AccessibilityManager.getEnabledAccessibilityServiceList` **and** a live ping from the service
   (a static `isConnected` set in `onServiceConnected`); the setting alone can be stale.
   - **Restricted settings (Android 13+, sideloaded APK).** The toggle is greyed out and the user
     cannot enable it until they go to the app's info page, tap the ⋮ menu and choose *Allow restricted
     settings*. Detect the case (SDK ≥ 33, service still off after returning from Settings, app not
     installed by a store) and show the exact path with a button that opens
     `Settings.ACTION_APPLICATION_DETAILS_SETTINGS`. This is the step where most people quit; it gets
     its own screen, not a toast.
4. **Battery**, `Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS`, plus a short per-OEM note
   (Xiaomi/MIUI, Oppo/ColorOS, Vivo/Funtouch, Realme, Samsung, OnePlus) that the app must be allowed to
   auto-start and must not be "put to sleep". Do not claim one intent works on every OEM; give the path
   in words for each and open the closest settings screen you can resolve.
5. **Self-test**, before onboarding finishes, the app opens its own test screen and asks the user to
   say "read this screen". If the transcript comes back and the snapshot shows the test screen's text,
   the service works and the app says so. If not, it says which step failed. Nobody should leave
   onboarding without one successful end-to-end pass.

The floating pill uses `TYPE_ACCESSIBILITY_OVERLAY`, which an accessibility service may add **without**
the "display over other apps" permission. Do not request `SYSTEM_ALERT_WINDOW`.

---

## 13. The UI

- **Pill**: a small draggable bubble that snaps to an edge, expands into the pill while working. Seven
  states, HOLD, LISTEN, CONFIRM, SAY, PLAN, STOPPED, ERROR, each with **Samrudh's own eye icon**, used
  as-is, downscaled only. He supplies the assets; do not redraw, recolour or generate substitutes.
- **Palette**: cream, marigold and teal on a warm neutral dark, per his existing Drishti identity. No
  blue tint, no neon gradients, nothing that reads as a default Material theme.
- **Confirm sheet**: names the app, the recipient or target, and the exact words or change, in one
  sentence; two buttons (Cancel / the action) and a voice "yes". Auto-cancels after 15 s.
- **Transcript chip**: what it heard, shown before acting, tappable to correct.
- **Settings**: trigger (bubble / quick-settings tile), language, brain mode, speech rate, keep-audio
  toggle, privacy (what is stored, delete everything), diagnostics (export the log as JSON).
- **Log**: one row per run, goal, language, steps with verdicts, duration; tapping a step shows the
  action, the expectation, what was observed, and the failure screenshot if any.
- **Accessibility of the app itself**: content descriptions on every control, 48 dp minimum targets,
  TalkBack passes on the pill, the confirm sheet and the log.

---

## 14. Data, privacy and what never leaves the phone

| Data | Where | Retention |
|---|---|---|
| Transcript of the last command | Room | until the user clears the log; "delete everything" wipes all |
| Plan, steps, verdicts, timings | Room | same |
| Failure screenshots | app-private `filesDir/failures` | max 20, 7 days, cleared on demand |
| Audio | nowhere by default | only if "keep audio" is on, then 24 h |
| Model files | app-private storage | until uninstalled |
| Optional API key | Keystore-wrapped store | until removed |

- No analytics SDK, no crash reporter that uploads content, no ads, no tracking.
- `Redactor` runs before any log write: it strips 4–8 digit OTP-shaped numbers, card-shaped digit runs,
  and anything inside a password node. Unit-test it.
- A package blocklist refuses to act inside banking, payment and password-manager apps, and says why.
- Two build flavours: `offline` (no `INTERNET` permission in the merged manifest, check it with
  `aapt dump permissions`) and `standard` (network brain optional, off by default).
- The privacy screen states exactly the table above. It must stay true; if the code changes, the screen
  changes in the same commit.

---

## 15. Build order, with a gate at every phase

One phase per session. Each gate is either a CI result or something Samrudh confirms on his phone.
Do not start the next phase until the gate passes.

| # | Phase | Gate |
|---|---|---|
| 0 | Gradle skeleton, modules, ktlint, CI (`test`, `assembleDebug`, `lint`) | CI green on a fresh clone; a debug APK is downloadable as a CI artefact |
| 1 | `SnapshotReader` + a debug "dump tree" screen | The tree of Settings and of YouTube Music is readable on a real phone, saved as a fixture in `app/src/test/resources/` |
| 2 | `Executor` + `Verifier` on three primitives (click, setText, scroll) against `:testapp` | Instrumented test drives the test app end to end; a deliberately wrong `expect` produces `CONTRADICTED`, not a pass |
| 3 | Voice in: capture → VAD → STT → transcript | Samrudh speaks 10 commands in each of the four languages; transcript shown; WER measured and written to `metrics/runs/` |
| 4 | Voice out + the seven pill states | Each state renders with his icon; speech in Telugu, Hindi, English confirmed on his phone |
| 5 | Brain: recipe router + local LLM with schema repair | 40 utterance→plan cases (10 per language) pass offline; malformed model output is repaired or refused, never executed |
| 6 | Pill overlay, confirm sheet, onboarding with the five permission steps | Samrudh installs the APK on a phone that has never had it, and reaches the self-test without help |
| 7 | The five recipes end to end on real apps | 10 runs per recipe on his phone; every run's verdicts in the log; successes and failures both recorded |
| 8 | Data, redaction, privacy screen, offline flavour | `aapt dump permissions` shows no INTERNET in the offline APK; redaction tests pass; "delete everything" leaves nothing |
| 9 | Benchmark harness + `voiceagent/docs/METRICS.md` filled | Every row in §16 has a number or the word "not measured" |
| 10 | Release: signed APK, README, install guide, release notes | A person who has never installed an APK can follow the guide and pass the self-test |

---

## 16. Metrics you must produce

Every row goes into `voiceagent/docs/METRICS.md` with a link to its run log in `metrics/runs/`. No row may be
filled from memory or from a single lucky run.

| Metric | How | Runs |
|---|---|---|
| Task success rate, per recipe | run the recipe N times, count `VERIFIED` completions | 20 per recipe |
| Verification honesty | of the runs reported done, how many were actually done when Samrudh checks by hand | 20 per recipe |
| False-abort rate | runs stopped as `CONTRADICTED`/`UNKNOWN` where the task had in fact worked | 20 per recipe |
| STT WER / CER per language | 50 utterances Samrudh records himself, transcribed by him as reference | 50 per language |
| Latency p50/p95 per stage | `Timing.kt` timestamps, exported | 100 runs |
| Battery | %/hour with the service on and idle; %/hour with 10 tasks | 1 h each |
| Memory | RSS with the LLM loaded / unloaded | 3 measurements |
| Cold start | app launch → ready to listen | 10 launches |
| APK size | per flavour, per ABI | each release |

If a number is bad, it stays in the document. A bad measured number is worth more than a good
unmeasured one.

---

## 17. Definition of done for v1

- [ ] The five recipes work on Samrudh's own phone, 10 consecutive runs each, with the log to prove it.
- [ ] No step ever reports `VERIFIED` from a snapshot older than its own dispatch (unit-tested).
- [ ] Every irreversible action stops for a confirmation that names recipient and content.
- [ ] Telugu, Hindi, English and Tenglish each have a measured WER and a working end-to-end path.
- [ ] The offline flavour has no INTERNET permission.
- [ ] Onboarding completes on a phone that never had the app, without help.
- [ ] `voiceagent/docs/METRICS.md` has every number, or says "not measured".
- [ ] README states what it cannot do, including the Play Store restriction.
- [ ] No commit, file or string mentions an AI tool or that upstream project's name; every commit is Samrudh's.

---

## 18. What not to do

- Do not add a fixed sleep to wait for another app. Settle on events, with a deadline.
- Do not treat `performAction == true` as success.
- Do not verify against a snapshot taken before the action.
- Do not retry a failed step more than once, and never silently.
- Do not add a feature that is not in §3.1 without asking.
- Do not put mock data, sample screenshots or invented numbers in the README, the release notes or the
  app.
- Do not add a dependency before writing its licence into `voiceagent/docs/DEPENDENCIES.md`.
- Do not let the tool commit with its own name, or add "generated with" lines anywhere.
- Do not claim a language works because one sentence worked.
- Do not touch payments, banking apps, OTP screens or password fields.
- Do not build an always-on wake word in v1; it costs battery and needs a trained model.
- Do not copy code from any repository you have not licence-checked.

---

## 19. How to work with Samrudh

- Small commits with plain messages ("verify the search field before tapping the result"). No walls of
  text in a commit body.
- At the end of each phase, report three things in five lines: what changed, what was measured, what is
  still not done. He reads the demo path, not the diff.
- Ask at most one question at a time, and only when the answer changes what you build. When the answer
  does not matter, pick the simpler option and say which you picked.
- Keep a `voiceagent/docs/STATE.md` with the current phase, what passes, what is broken, and the next three tasks.
  Update it at the end of every session so the next session does not re-derive it.

---

## Appendix A: constants

```
applicationId      com.samrudh.drishti
service class      com.samrudh.drishti.service.DrishtiAccessibilityService
minSdk             29
sample rate        16_000 Hz mono, 20 ms frames
VAD silence        700 ms to end an utterance
VAD onset          3 voiced frames
utterance cap      12 s
settle quiet       250 ms
default timeout    4_000 ms per step
confirm timeout    15 s
snapshot cap       400 nodes / 60 KB
LLM output cap     220 tokens (plan), 120 tokens (summarise)
```

## Appendix B: the five recipes, as plans

1. **play_song**, slots: `song`, optional `app` (default YouTube Music). Launch → tap Search → set text
   → submit → wait for results → click the first result whose title fuzzy-matches → expect the
   now-playing bar to contain the song title. If the app is Spotify, the same shape with its ids.
2. **send_message**, slots: `contact`, `text`, optional `app` (default WhatsApp). Launch → search the
   contact → open the chat → tap the input → set text → **confirm** → tap send → expect the message text
   present in the thread, below the previous last message.
3. **set_alarm**, slots: `time`. Launch Clock → Alarm tab → add → set hour and minute → save → expect a
   row containing the formatted time and the alarm switch on.
4. **set_timer**, slots: `duration`. Launch Clock → Timer tab → enter digits → start → expect a running
   countdown showing the remaining time.
5. **read_screen**, no actions. Snapshot → summarise → speak. If the tree is empty, screenshot and say
   it cannot read this screen rather than guessing.

Every recipe ships with at least ten phrasings per language in `RecipesTest`, including Tenglish
("youtube music lo Kesariya play cheyyi", "Amma ki message pampu, late avutha").

## Appendix C: first commands

```bash
# 1. create the project in Android Studio: Empty Compose Activity, package com.samrudh.drishti
# 2. put this file at AGENTS.md in the repo root, commit it as Samrudh
git init && git add AGENTS.md && git commit -m "add the build contract"
# 3. phase 0
./gradlew test assembleDebug
```

Paste this file into the tool once, then say: **"Phase 0. Read AGENTS.md and build only phase 0. Stop
at the gate and show me the CI result."** Repeat per phase, replacing the number.
