# What would prove each item on a phone

Every item below is written, most are unit tested on the JVM, and none has ever run on Android. This
page is the other half: for each item, the one fact that a device would settle, the exact steps, and
what counts as evidence. A green tick is not evidence; a command whose output can be pasted is.

The package id is `app.drishti` and the activity is `app.voiceagent.ui.MainActivity`, so the two
constants used below are:

```
PKG=app.drishti
ACT=$PKG/app.voiceagent.ui.MainActivity
```

Before any of it: the build installs and opens at all.

```
adb install -r app-debug.apk
adb shell am start -n $ACT
adb logcat -c && adb logcat -s AndroidRuntime:E
```

Evidence: the app is on screen, and the logcat filter stays empty for a minute. A crash here makes
every item below moot, which is why it is first.

## 1. The confirmation gate

**The fact:** a step that cannot be undone does not run until it is confirmed, and the same
confirmation cannot be spent twice.

Steps: type `lock chey`, press Run. The Confirm button appears with the sentence naming the target.
Press Confirm once. Then, without speaking again, try to run the same plan a second time.

Evidence: the first Confirm locks the phone; the second run shows the gate refusing rather than
locking again. `adb shell dumpsys power | grep mWakefulness=` reads `Asleep` after the first, and the
second attempt leaves it asleep without a second lock event in `adb logcat -s Drishti`.

## 2. Stop

**The fact:** a stop is honoured between steps, and the report says which steps ran and which did
not.

Steps: run a multi-step plan (see 7), press Stop after the first step lands.

Evidence: the phone stops acting at the next boundary, and the report on screen names the steps that
ran and the steps that did not. That sentence is the artifact - paste it.

## 3. Actions

**The fact:** a tap, a text entry and a scroll reach a real app and the verifier reads back the
result from a snapshot taken after the dispatch.

Steps: `settings` then `wifi` - open the Settings app by voice and toggle one switch. Then repeat in
YouTube Music: play, pause.

Evidence: the switch on the phone actually moved, and the app's own answer says what it verified.
`adb shell dumpsys window | grep mCurrentFocus` shows the package that ended up in front.

## 4. Voice ID

**The fact:** with an enrolment on file, the owner's voice is accepted and a different voice is
refused with the score that decided it.

This is the one item that needs him personally, so here is the whole of it, two sentences he can
follow and then the exact steps.

**The two sentences:** "Say `lock chey` three times to enrol - that is your voice on file. Then say
it once yourself and once have someone else say it; the phone should obey you and refuse them, and
it will say the score it used."

The exact procedure:

1. Settings, Voice ID, "Enrol my voice (3 clips)". When it asks for each clip, say the same short
   phrase all three times, in your normal voice and distance: `lock chey`. Not a sentence - the same
   two words, so the three clips differ only by the room.
2. Say `lock chey` yourself, in the same room, without moving closer to the phone. It must accept,
   and it should name a score above the threshold shown on that screen.
3. Hand the phone to a second person, at the same distance, and have them say the identical words.
   It must refuse, and the refusal must name a score below the threshold.

Evidence: two different answers to the same two words, with both scores written down, plus the
threshold in force at the time. If the second person is accepted, that is a fail and the number to
send me is the score they got. If he is refused, the number to send me is the score he got - a
refusal of the owner is just as much a result as a wrong acceptance.

Audio cannot be injected through adb, so this one needs a person in a room with the phone - it
cannot be automated on the emulator.

## 5. Skills

**The fact:** a phrase no recipe covers reaches the skill library and its plan passes the same
verification as a recipe.

Steps: say a phrase the six built-in skills cover but the six recipes do not, with Groq off.

Evidence: the plan on screen came from a skill, and its steps carry expectations. With Groq off this
also proves the local path is the default.

## 6. Vision behind its switch

**The fact:** with screen pictures off, no frame leaves the phone - because none is taken.

Steps: leave the switch off, put the phone in airplane mode, run a task that a tree-only reader
would struggle with (an app drawn on a canvas).

Evidence: the app refuses or degrades, and nothing is captured. Then turn the switch on and repeat:
still nothing leaves, because there is no capture path yet. The proof here is an absence, so the
evidence is `adb shell dumpsys netstats detail | grep $PKG` showing no new bytes across the run.

## 7. Multi-step

**The fact:** one approval covers the whole plan, the steps run in order, and each one is verified
before the next starts.

Steps: say a three-step instruction, approve once, watch.

Evidence: no second prompt appears between steps, and the report lists all three as verified. If one
step fails, the report names it and the ones after it as not run.

## 8. The Groq brain behind its switch

**The fact:** with the switch off, an uncovered phrase is refused locally; with it on and no key, it
is still refused; with a key, the request is made.

Steps: three runs, one per state, in airplane mode for the first two.

Evidence: two refusals that name the reason and one network call. `adb logcat -s Drishti` shows the
refusal sentences verbatim; paste them.

## 9. The floating bubble over other apps

**The fact:** the bubble appears over an app that is not ours, and dragging it keeps it on screen.

Steps: grant draw-over-other-apps, turn the bubble on in Settings, open another app, drag the bubble
to a corner, tap it.

Evidence: the window is visible over the other app (`adb shell dumpsys window windows | grep $PKG`
lists an overlay window while the foreground package is something else), and tapping returns to
Drishti. `adb shell appops get $PKG SYSTEM_ALERT_WINDOW` reads `allow`.

## 10. The background service

**The fact:** closing the app leaves the bubble and its service alive.

Steps: turn the bubble on, swipe the app away from recents, then tap the bubble.

Evidence: `adb shell dumpsys activity services $PKG` still lists the service as foreground after the
app is swiped away, and the bubble still responds. Then `adb shell am force-stop $PKG` and confirm
the bubble disappears - a force stop must win.

## What the emulator can settle, and what it cannot

The emulator can settle 1, 2, 3, 5, 7, 8, 9 and 10, and the install itself. It cannot settle 4,
because a microphone needs a room, and it can only partly settle 6, because an emulator's network is
not the phone's.

That split is the honest shape of the CI run: eight of ten, plus the one that decides whether the
other seven matter - the app opening at all.
