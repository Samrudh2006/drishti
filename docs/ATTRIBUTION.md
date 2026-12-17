Drishti
=======

Drishti is our layer on top of open-source work. This file records what came
from where. The upstream notice is kept intact in NOTICE at the repository root,
next to Drishti's own MIT licence in LICENSE.

Vendored engine: freefall
  Source:  https://github.com/walidboulanouar/freefall
  Commit:  027b9aa6bb363acadb06f3843113fe5f9ee093ae (see PINNED.txt)
  Licence: MIT (LICENSE-freefall)
  What we use: the whole source tree - the Python brain in src/freefall, the
  Rust clients in clients/ (Windows client: Windows.Graphics.Capture, UI
  Automation, PostMessage background input, SendInput drive mode), and the
  protocol in protocol/drishti-protocol.v1.json.
  Windows binary: the official release asset Freefall-windows-x64.msi from
  v0.2.0, verified against the release's SHA256SUMS before install. No Rust
  toolchain is needed on the machine.

Kept as reference, not built: the Rust clients in clients/
  Provenance: the same source and commit as above (027b9aa6bb363acadb06f3843113fe5f9ee093ae,
  MIT). Nothing in this product builds, imports or ships them; they are kept to read,
  and scripts/engine_ratio.py counts them separately from product code for that reason.

Idea only, no code: mouse takeover
  Source:  https://github.com/wr-web/openskydive (commit fc4362a4f1d60e9e933a5f11f6c4d4cb8077796f)
  Licence: Apache-2.0
  What we took is the idea, not the code: a real click by the person cancels the
  task, and injected input is ignored. No file in this tree is copied from or
  adapted out of that project, so its licence text is not shipped here. The
  mouse hook that does exist in this tree is freefall's own: the vendored client
  installs WH_MOUSE_LL in clients/windows/src/win/monitor.rs and turns it into
  user events in clients/windows/src/hooks.rs, both under freefall's MIT licence
  above, and both byte-identical to the pinned commit. Our own hook,
  src/drishti/client/hotkey.py, is a keyboard hook.

Ideas taken, no code: EschatiaLabs/localdive (Apache-2.0) - the decision path
that scores a short list of labelled actions and reads first-token logprobs
instead of generating a plan.

Which file covers which tree:
  LICENSE              Drishti's MIT licence, Copyright (c) 2026 Samrudh Dwivedula,
                       covering the whole repository - and the licence GitHub reads
                       for the repo. It carries nothing but the standard MIT text,
                       so it is read as MIT rather than as an unrecognised file.
  NOTICE               the upstream MIT notice, Copyright (c) 2026 Freefall
                       contributors, kept verbatim for the tree derived from it
                       (src/vendored, clients/ and protocol/). MIT requires that
                       notice to travel with the code it covers, so it sits at the
                       root where the code and the licence are, and this file says
                       what it covers.
  this file            what came from where: the pinned upstream commit, every
                       vendored file we changed, and the two ideas taken without
                       any code. It is a record, not a licence.

Patched vendored files (our changes, not upstream's)
  While any vendored code remains, every file we changed is recorded here, with the
  commit that changed it and the pinned commit it sits on top of. Eleven entries over eight files,
  with each path written as it was when that change landed:

  1. src/freefall/audio/stt.py (Drishti: priming for mixed-language speech)
     Change: `OpenAITranscription` takes a `prompt` and sends it in `form()` as the
     OpenAI transcription API's `prompt` field, only when it is set. This is how the
     shipped recogniser is primed for speech that mixes Telugu and English; with the
     setting empty, nothing is sent and the request is upstream's.
  2. src/freefall/config.py (Drishti: two speech settings)
     Change: adds `stt_prompt` and the `FREEFALL_STT_PROMPT` / `FREEFALL_STT_LANGUAGE`
     env names next to the existing `stt_language`. Both empty by default.
  3. src/freefall/server/session.py, +70 / -1, from badeba5 (Drishti: indicator and queue)
     Change: adds `self.indicator` and `enable_indicator(gui)`, which imports
     drishti.indicator and builds the floating strip; `_feed_indicator(value)` maps
     the brain's labels to indicator states; `_enqueue` and the drain replace the
     single `tasks.add(text, activate=True)` at the task-start site.
  4. src/freefall/server/session.py, +6 / -1 (Drishti engine switch)
     Change: the brain is built through `drishti.engine.select.session_brain_class(
     engine_from_env())` instead of the class name directly, so DRISHTI_ENGINE=ours
     selects our engine and unsetting it restores the vendored one. The default is
     unchanged: with no variable set, the class returned is the vendored SessionBrain.
  5. src/freefall/capture/backends.py, +6 / -0, from cb4ee2d
     Change: `make_backend(prefer=...)` accepts "ladder" and returns
     `drishti.capture.win_capture.default_ladder()`. Opt-in only: "auto" still picks
     the backend that worked before, so the ladder can never be the reason capture
     stops working.
  6. src/freefall/cli.py, +1 / -1, from cb4ee2d
     Change: "ladder" added to the --capture-backend choices, so the ladder can be
     selected from the command line.
  7. src/freefall/providers/__init__.py, deleted in the providers port
     Change: the provider adapters are ours now, in src/drishti/engine/provider, and
     the vendored src/vendored/providers/ package is gone rather than patched. This
     entry used to describe a switch inside it.
  8. src/vendored/cli.py, +1 / -1, from 0d7b632 (Drishti update module)
     Change: the update subcommand is added from `drishti.update` instead of the
     vendored module's own `.update`. Nothing else in the file changed.
  9. src/vendored/update.py, deleted in 0d7b632
     Change: the update checker is ours now, at src/drishti/update.py, and the
     vendored file is gone rather than patched. Its behaviour was pinned in
     tests/test_update_characterization.py before it went.
  10. src/vendored/brain/loop.py, +1 / -1, from 07b2f85 (Drishti task store)
     Change: the brain imports `TaskStore` from `drishti.engine.tasks` instead of its
     own `..tasks` package, which is how a session runs on our store. Nothing else in
     the file changed.
  11. src/vendored/cli.py, +1 / -1, from 07b2f85 (Drishti task store)
     Change: the same one-line import change at the CLI's task-store site. This is the
     second change to this file; the first is entry 6.

  (session.py appears twice because it carries two independent changes: the
  indicator/queue work and the engine switch.)

  The next sentence is a claim that has NOT been re-checked since the providers and
  update ports, nor since the engine work after them, and the path src/freefall above
  is now src/vendored. It was true at the last tree diff against upstream:
  everything else under the vendored source, all of clients/ (84 files) and all of
  protocol/ (both files) was byte-identical to 027b9aa6bb363acadb06f3843113fe5f9ee093ae,
  as were README-freefall.md and LICENSE-freefall. Until the diff is run again, treat
  the list of patched files above as incomplete: other vendored files have been
  edited since (for example src/vendored/server/session.py, brain/loop.py).

  How this list is checked: a tree diff against upstream at the pinned commit. A
  `git log` over the vendored tree cannot see a patch that was already in the tree
  when the baseline commit was made, which is how an earlier version of this list
  came to have two entries instead of three. The diff is the source of truth; the log
  is only a convenience.

Our code: everything in src/drishti - the task splitter, the file builder, the
speech backends, the free-model list, the command line, the install and run
scripts, the Windows notes.
