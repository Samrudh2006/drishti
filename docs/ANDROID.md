# Android

He said yes to this on Dec 18 09:10 ("And also android ki kuda plan cheddamaa" / "Chesey aithe") and there has been nothing. This is the plan, not the code: what the two possible Android products are, what each one costs, what is shared with the Windows build and what has to be written again for a phone, and what a person would actually get at each step.

There are two different products here and they are not the same project. Track A is the phone as a second screen and a microphone for the Windows brain. Track B is Drishti running on the phone itself. Track A is a week's work because most of it exists; Track B is months because the three things a computer-use agent needs - seeing the screen, reading the controls, touching them - have to be written against Android's own APIs, and the planner has to run on a phone.

## What already exists, and what it is worth

`src/drishti/phone/` already serves a page from the PC on the local network, pairs it with a six-digit code printed on the PC, and asks the running session for a task through the owner-only control channel. The client the person already has on the PC carries the lines out, so the phone inherits the safety gate, the modes and the confirmations. `docs/PHONE-TUNNEL.md` adds the away-from-home route through a Cloudflare tunnel, off by default.

That is Track A with a browser as the app. What it is missing is a real app around it, voice, the screen, and notifications.

## Track A - the phone as a remote for the Windows brain

One week of evenings, and it makes the phone useful now rather than in the spring.

| Step | What it is | What proves it |
|---|---|---|
| A1 | An installable Android app around the page that exists: WebView over the paired origin, the pairing remembered, a foreground service so the connection survives the screen going off | The APK installs on his phone, pairs with the code from the laptop, and a task typed on the phone runs on the laptop with the app in the background |
| A2 | Hold-to-talk on the phone: audio to the brain's existing streaming STT and VAD (`audio/stream.py`, `voice/turns.py`), or Android's own recogniser as a tier | A Telugu sentence said into the phone produces the same task as the same sentence typed |
| A3 | The screen on the phone: the client's frames over the same authenticated origin, at a low frame rate | The phone shows the laptop's screen while a task runs, and the frame rate is measured |
| A4 | Notifications for done, failed, and "it needs an answer" | A confirmation asked on the laptop is answered from the phone, and the notification arrives with the app closed |
| A5 | Pairing hardened: the code is one-use, the cookie is scoped, and the app says which laptop it is paired to | Pairing the wrong phone fails, and the laptop's page shows which device is paired |

A1 to A3 are the ones that matter and they are about four days. A4 needs a push route: a Google Firebase project (free, but a Google dependency) or a socket the app keeps open while it is running. That choice is his.

Cost: **one week**, and the phone is a working remote.

## Track B - Drishti on the phone itself

The real thing: the phone sees its own screen, reads its own controls, taps them, hears and speaks. Months, and worth being blunt about which months.

### The three seams a computer-use agent has

The Windows build is split at exactly three places, and that split is what makes this plan possible at all:

- **Seeing** - `src/drishti/capture/` turns the screen into a `Frame` (JPEG, downscaled, with its pixel size).
- **Reading the controls** - `elements.py` and `act/ax.py` turn the accessibility tree into the numbered vocabulary the model answers with (`press #7`).
- **Touching** - `src/drishti/act/` turns a command into real input on the platform.

Everything above those three - the engine loop, the gate, the modes, the confirmations, the instant grammar, the drawing lane, the skills format, the journal and undo, the providers, the prompts, the evals - is platform-neutral Python and does not have to be written again.

### What Android gives us at each seam

| Seam | Android API | What it costs |
|---|---|---|
| Seeing | `MediaProjection` + a foreground service with its own notification | A consent dialog every session; Android can stop the service under battery pressure |
| Reading the controls | `AccessibilityService` - node tree with text, ids, bounds and actions | The largest native piece: mapping the node tree onto our element vocabulary, and keeping it fast enough to be read per frame |
| Touching | `AccessibilityService` node actions and `dispatchGesture` | Gestures are asynchronous and can be cancelled by the system; a failed gesture is a refusal to report, not a crash |
| The eye on screen | `SYSTEM_ALERT_WINDOW` overlay | The pill is Win32 today (`pill/win.py`); the overlay is a new drawing surface |
| Hearing | Android's on-device recogniser, plus the existing tiers | Telugu and Hindi quality depends on the language packs installed |
| Speaking | Android TTS, plus the existing tiers | Worse than ElevenLabs, and he has said the voice matters; this is the one place the phone will sound worse than the laptop |
| The brain | Chaquopy (CPython inside the APK) | APK grows by roughly 40 MB, and the build gets a second toolchain |

### The brain on the phone: three ways, one recommendation

1. **Chaquopy** - embeds CPython in the APK and runs `src/drishti` unchanged. Keeps one brain and all its tests. Costs build complexity and APK size.
2. **Rewrite the loop in Kotlin** - cleaner app, and throws away the Python brain, its 5,600 tests and every fix of the last three days.
3. **The phone captures, the laptop thinks** - the phone sends frames to the brain over the tunnel. Least new code, but it needs the laptop on and awake, and it is not an app that works on its own.

Recommendation: **1**. One brain, one set of tests, and the seams above are the only native code.

### Milestones

| Step | What it is | What proves it |
|---|---|---|
| B1 | The shell: APK with the overlay eye, the settings screen for a key, a task box, and the brain embedded and answering a canned task | Installs on his phone; the eye draws over another app; a typed task reaches the brain |
| B2 | Seeing: MediaProjection capture feeding a real `Frame` into the engine | A frame of the home screen reaches the brain and the model describes what is on it |
| B3 | Reading and touching: the accessibility tree mapped onto the element vocabulary, `press #N` and `type` carried out as node actions, gestures for drag and scroll | A scripted task on a real phone - open Settings, turn on Wi-Fi - with the change read back from the tree, not from the ack |
| B4 | Hearing and speaking, in Telugu, Hindi, English and Tenglish | A spoken Telugu sentence produces the same task as the typed one; the answer is spoken back |
| B5 | The gate, the modes, the confirmations and the drawing lane on Android, with the same sentences | Guide mode never acts; a confirmation is answered on the phone; "paint lo donkey veyyi" draws in an Android canvas app |
| B6 | A signed release APK, an update path, and the same "it works on his phone" proof the Windows build still owes | He installs it from a link and uses it for a day |

B1 to B3 are the hard part and they are the whole product: an agent that cannot see, read or touch is a chat window with an eye on it.

Cost, at the pace the Windows build has actually gone: **B1-B3 about four weeks of evenings; B4-B6 another three to four.** Not a weekend, and not something to promise a date for before B2 has run once on a real phone.

### Two risks worth naming now

- **The Play Store is probably not the route.** Google's policy limits the accessibility API to apps whose purpose is helping people with disabilities, and an automation agent is not that. The APK has to be shipped directly, which means a download link and a "install from unknown sources" step - the same class of warning the Windows installer already has. Check the policy as it reads on the day, not as it reads here.
- **Android kills background work.** A foreground service survives, but battery optimisation, vendor task killers and the screen going off all interfere. The pill and the capture have to be tested on his actual phone, not on an emulator, and the app has to say what it lost when the system stops it rather than going quiet.

## Order

Track A first: a week, and his phone becomes a working remote for the thing he already has. Track B after, starting with B2 (can we capture the screen at a usable rate on his phone) because that is the cheapest question with the largest answer - if MediaProjection cannot keep up, the rest of Track B is a different design.
