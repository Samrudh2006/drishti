# The theme, and where every mark in it came from

The app is his, not stock Material. Ink ground, cream text, marigold as the one accent, leaf for the
lens and a verified step, kumkum for error and stop. There is no light theme and no blue anywhere.

## Palette

Taken from the Windows client's `assets/brand/tokens/tokens.json` and the colour block of its
`assets/ASSETS.md`; the same values live in `res/values/colors.xml` and `ui/theme/Palette.kt`.

| Name | Hex | Used for |
|---|---|---|
| ink | `#151B2B` | the ground, the pill body, the pupil |
| cream | `#FBF1DE` | text, the marks, hairlines |
| leaf | `#1E5B45` | the lens, a verified step, the Run control |
| marigold | `#E9A13B` | the one accent: Speak, Confirm, the live step |
| kumkum | `#C2402E` | error, stop |
| launcher ground | `#FAFAF2` | the exact white of his eye tile, so the icon mask meets the artwork without a seam |

## The artwork

His files, copied unchanged and only ever scaled down. No redraws, no variants, no new drawings.

| In the app | From `github.com/Samrudh2006/drishti` | sha256 |
|---|---|---|
| `drawable-nodpi/eye_mark.png` | `assets/icon/eye-tight.png` | `bb00029b938dd32774180eaa8f0f90cecdc7850e082f47bb5cc1d0f80174192a` |
| `drawable-nodpi/launcher_tile.png` | `assets/brand/drishti-tile.png` | `8297054de2cda93dffae64faf10c371e64537e75a64de841053fb0a98a68ada4` |
| `drawable-nodpi/state_hold.png` | `assets/icons/png/drishti-state-hold-132.png` | `1b14478f4fed8a789143f6d5bd10dad2daae86e3686c482d618dfcf47d0d997d` |
| `drawable-nodpi/state_listen.png` | `assets/icons/png/drishti-state-listen-132.png` | `6f9ff59178b50f49e86b265fabc3e67bb8275b9dd877dfcbeadfc765051ef2b9` |
| `drawable-nodpi/state_confirm.png` | `assets/icons/png/drishti-state-confirm-132.png` | `d7375cce3a86a07ae5d26072f406a7c2e2325d8107543c9c73697faa20efd3f2` |
| `drawable-nodpi/state_say.png` | `assets/icons/png/drishti-state-say-132.png` | `9a54380291b0e59453f340e464b5f70acb6b3d5f93226001b9422514deca3cc7` |
| `drawable-nodpi/state_plan.png` | `assets/icons/png/drishti-state-plan-132.png` | `f4d599fbb8897aee51c7da8d7b8b8bff74ce81eea6dea5df18fba9d508384915` |
| `drawable-nodpi/state_stopped.png` | `assets/icons/png/drishti-state-stopped-132.png` | `d95aaf5c430e774ae10793e3cb6410c14fa5482a40f3051d22f6c4286a4dd18c` |
| `drawable-nodpi/state_error.png` | `assets/icons/png/drishti-state-error-132.png` | `8b54a79c725445cd87f3c7491898886c61d8418b24dee83ab294d8b72cfd814a` |

The `assets/brand/png/app-icon/*` files in that repo are the older mountain mark, not his eye, and
are deliberately not used here.

The launcher icon is an adaptive icon: `mipmap-anydpi-v26/ic_launcher.xml` puts his tile at 66% of
the icon (the safe zone) over the tile's own white, so no launcher mask can crop the eye.

## The seven states

Each one is a state the app is really in, not decoration.

| State | When | Mark |
|---|---|---|
| hold | nothing is running | `state_hold` |
| listen | the microphone is open | `state_listen` |
| confirm | a plan is waiting for a yes | `state_confirm` |
| say | an answer is being spoken | `state_say` |
| plan | steps are being carried out | `state_plan` |
| stopped | a plan was cancelled | `state_stopped` |
| error | it refused, or a step did not land | `state_error` |

A verified step has no mark of its own. Step rows use `state_plan` while a step is in flight,
`state_error` when it did not land and `state_stopped` when it was never run; a step that verified
is the word "done" in leaf. No eighth drawing was made.

## Type

`Quicksand` 700 for the wordmark and `Noto Sans` 400/500/700 for everything read, both variable
fonts, both under the SIL Open Font License (`docs/licenses/OFL-Quicksand.txt`,
`docs/licenses/OFL-NotoSans.txt`). Weights are set through the font's variation axis, so nothing is
synthesised bold.

## Screenshots

`app/src/test/java/app/voiceagent/ui/ThemeScreenshotsTest.kt` renders the real composables through
Robolectric's native graphics and writes PNGs to `app/build/screenshots/`. That is a render of the
same screens the app runs on the JVM; it is not a capture from a phone, and nothing here claims a
device run.

```
./gradlew testDebugUnitTest --tests 'app.voiceagent.ui.ThemeScreenshotsTest'
```

This box has 1 CPU and 2 GB, so the screenshot task is run with a fixed 640 MB test heap; the whole
suite and the screenshots together can exhaust the machine and take the Gradle daemon with them.
Run the screenshots on their own if that happens.
