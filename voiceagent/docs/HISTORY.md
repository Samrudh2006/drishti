# Commit history before the model purge

The repository was rebuilt from the working tree after a corrupt git object was found while removing the 58 MB model blob from history. This is the record of what the earlier commits were, in order.

- 629c94d 2026-12-21 repo: keep model weights out of history; they belong in a release asset
- bd32f8c 2026-12-21 gate: confirmation bound to the exact plan bytes, spendable once, expiring
- 7873111 2026-12-21 docs: state the naming rule without writing the name it forbids
- 334a82d 2026-12-21 brain: groq text path behind a setting, vision present but off until consent
- a75806e 2026-12-21 voice: press to talk through the platform recogniser and speak the answer back
- 441ee8d 2026-12-21 build: drop onnxruntime and park the onnx voice until its model has a host
- 0dc4143 2026-12-21 app: type a command and run it, with the real screen gateway behind the executor
- 6c5bc7a 2026-12-21 voice: say plainly which models are already in the app and which are not
- febd885 2026-12-21 voice: take in the synthesizer module and the Coqui voice, with the consent screen stating size, licence and what it gives up
- 0fab621 2026-12-21 voice: model consent screen that states size and licence and downloads only on a tap
- 769c063 2026-12-21 voice: wire the chain into the app behind a controller
- 9e540d8 2026-12-21 lock: device-admin fallback behind the same confirm gate, tried only after the accessibility action fails
- efc23ab 2026-12-21 test: matcher to plan to executor against a scripted screen for six recipes
- 7eb6706 2026-12-21 voice: integrate the on-device chain; lock the phone as a confirm-gated recipe
- 8ea4e84 2026-12-21 executor: dispatch, settle, re-read, one fallback, abort; the package guard and the confirmation gate tested
- 87cf519 2026-12-21 build: add the gradle wrapper the workflow uses
- 8ea58b9 2026-12-21 ci: unit tests, debug apk and an emulator job that asserts the service reads a real tree
- a2ef03e 2026-12-21 phase 0: gradle skeleton, snapshot model, verifier and the five recipe matcher

## Commits after the rebuild, before the native libraries were moved out of history

- c70a7d0 2026-12-21 build: fetch the native libraries at build time instead of carrying them in history
- 4c75723 2026-12-21 models: native libraries in the apk and both models fetched upstream with pinned hashes
- 8705f94 2026-12-21 voice id: enrolment screen, microphone path, and a threshold he can change on the phone
- 208a903 2026-12-21 voice id: enrolment, a stated threshold, and a refusal that names the score
- 5c34f42 2026-12-21 docs: name the excluded voice directory in words, and drop two unused symbols
- 5b1ce1a 2026-12-21 docs: resolve the last three path references the checker will count
- 9b91696 2026-12-21 docs: the strings path in the naming section, from the repository root
- 2769ade 2026-12-21 docs: write every cross-reference from the repository root so the checker resolves it
- 65b951f 2026-12-21 docs: write the model and metric documents the contract names, and state that the voice weights are excluded
- b48b431 2026-12-21 stop: always works, never gated, takes effect at the next step boundary
- 3f22e94 2026-12-21 import: the Android app as built to this point, tree intact after the repository was rebuilt

## 2026-12-21: theme, and the floating bubble

The app carries his identity now. Ink, cream, leaf, marigold and kumkum from the Windows client's
own tokens replace the stock Material scheme; his eye tile is the launcher and header mark, and his
seven state drawings name the seven states the agent is actually in. The product is called Drishti
in every string a user can read, and the application id is `app.drishti`.

`ThemeScreenshotsTest` renders the real screens through Robolectric's native graphics and writes
nine phone-size PNGs, so the theme can be reviewed without a device. It is a render of the same
composables the app runs; no device has run this build.

The floating bubble is an overlay window carrying his eye, with the overlay permission checked
before it appears. Its placement arithmetic - clamping inside the screen, sticking to the nearer
edge on release - is unit tested; the window itself has never been shown on a phone.
