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
