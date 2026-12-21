Drishti
=======

Drishti is our layer on top of open-source work. This file records what came
from where. The upstream notice is kept intact in NOTICE at the repository root,
next to Drishti's own MIT licence in LICENSE.

Upstream project: freefall
  Source:  https://github.com/walidboulanouar/freefall
  Commit:  027b9aa6bb363acadb06f3843113fe5f9ee093ae (see docs/PINNED.txt)
  Licence: MIT (the upstream notice - its copyright line, permission text and
  warranty - is reproduced verbatim in NOTICE; the one line not carried is the
  heading "MIT License", which NOTICE replaces with its own header)
  What we use: the whole source tree. Its Python brain was renamed into the
  product as src/drishti and is being rewritten there module by module; how much
  of it is still upstream's is recorded below. Its Rust clients sit in clients/
  (Windows client: Windows.Graphics.Capture, UI Automation, PostMessage
  background input, SendInput drive mode), kept as reference. Its wire protocol
  is protocol/drishti-protocol.v1.json: the pinned document under our name, with
  the events we have added since (see "Kept as reference" below).

Kept as reference, not built: the Rust clients in clients/
  Provenance: the same source and commit as above (027b9aa6bb363acadb06f3843113fe5f9ee093ae,
  MIT). Every file under clients/ that differs from the pinned commit is named in the list
  below with the phase that changed it, and the files that list does not name are unchanged -
  today .gitignore, deny.toml, rustfmt.toml, core/fixtures/frame.jpg and
  linux/fixtures/gtk_fixture.py, which is configuration and fixtures and no source file.
  The list is derived from the tree by a test that compares every file against the pinned
  commit, so it cannot go stale the way a count in this paragraph would. The clients stay a
  derivative work of the pinned tree even where every file in it has been changed: most of
  the directory still descends from that commit, so the upstream notice in NOTICE is required
  for the directory as a whole, not only for the files that are still unchanged. The phases, in
  order: the few files changed before today, the protocol phase of 2026-12-19 in which the
  wire contract became ours, the input and capture phases that followed it, and the
  clean-room phase of 2026-12-19 in which the last client code that was still upstream's
  was rewritten as ours and the crates, the binaries and the two launchers took our name,
  and the rename phase of 2026-12-20 in which the shared core crate - the one every other
  crate depends on, and the last to keep the upstream name - became `drishti-client-core`.
  A phase is named by its subject and
  date rather than by a hash,
  because a patch cannot know the hash it will land under: the protocol phase's first
  commit is `protocol: the crate is ours, and every payload in the document has a type`.
    clients/Cargo.lock                 the gate crate's four packages removed (8e2210d),
                                       then the protocol crate's new name (the protocol phase)
    clients/Cargo.toml                 rust-version 1.88, which the crate needs
                                       (80e4075), the gate crate's workspace entry and
                                       its two regex dependencies gone (8e2210d), then
                                       the protocol crate's new name (the protocol phase),
                                       then the core crate's new name in the workspace
                                       dependency (the rename phase)
    clients/MONOREPO.md                the protocol file's new name (caa786a)
    clients/README.md                  the Linux e2e script's path (60547cc)
    clients/core/Cargo.toml            the protocol crate's new name (the protocol phase),
                                       then its own name: drishti-client-core (the rename phase)
    clients/core/src/backend.rs         the tree's node in the Accessibility seam
    clients/core/src/effect.rs         new: what changed after a line was posted, and the
                                       tally that keeps "posted" apart from "seen" (the input phase)
    clients/core/src/fakes.rs           the fake reader's tree, and a scripted read
                                        for an app that answers late
    clients/core/src/lib.rs            the protocol crate's new name, in the re-export
                                       (the protocol phase)
    clients/core/src/lines.rs          the protocol file's new name, in a comment
                                       (caa786a)
    clients/core/src/media.rs          the media header moved into the protocol crate;
                                       this file re-exports it (the protocol phase)
    clients/core/src/plan.rs           a line plans input events or a named reason it posts
                                       none, so a line that posts nothing cannot pass for a
                                       post that did nothing (the input phase)
    clients/core/src/privacy.rs        the element table carries help, ancestor and
                                       dialog, which the type had dropped (the protocol phase)
    clients/core/src/runner.rs         the run's last line is the tally: attempted, posted,
                                       refused, and how much of it was seen (the input phase)
    clients/core/src/safety.rs         the mode gate is a table of named gates, and a refusal
                                       carries the brain's code and the reason a person reads
                                       (the input phase)
    clients/core/src/screen.rs          ours, new: the image, the crop, the Private
                                        composite, the dead-frame test and the
                                        capture ladder
    clients/core/src/session.rs        "Model busy" joins the labels that end a task
                                       (2802952), then "Needs a model" and
                                       "Allowance used up" (62f040b), the four selection
                                       events (ca5ca1a), and every field the contract
                                       defines (the protocol phase)
    clients/core/src/transport.rs      the websocket layer carries the protocol's own size
                                       ceiling, a send has a deadline, and the address that
                                       connects is the address that was checked (the input phase)
    clients/protocol/tests/one_definition.rs
                                       new: a payload type is defined once in the crate, and a
                                       test reads the source to say so (the protocol phase)
    clients/core/src/tree.rs            ours, new: the element tree, the value a
                                        table entry carries, the drops it counts,
                                        the read-back and the two coordinate spaces
    clients/core/tests/brain_e2e.rs     the tree's node
    clients/core/tests/session_fake.rs a test per ending label (62f040b), for the
                                       selection answers (ca5ca1a), and for the fields
                                       the client now carries (the protocol phase)
    clients/core/tests/spec.rs         the protocol file's new name (caa786a), the
                                       selection events (ca5ca1a), and the payloads the
                                       client sends (the protocol phase)
    clients/linux/Cargo.toml                     the crate and its binary are drishti-linux (the clean-room phase)
    clients/linux/packaging/AppRun               the client path is ours, and the brain it starts is drishti.cli (the clean-room phase)
    clients/linux/packaging/build-appimage.sh    the crate, the AppImage, the desktop file and the installed package are ours (the clean-room phase)
    clients/linux/packaging/drishti.desktop      renamed from freefall.desktop; Name, Exec and Icon are ours (the clean-room phase)
    clients/linux/packaging/drishti.svg          renamed from freefall.svg; the drawing is unchanged, the name was the filename (the clean-room phase)
    clients/linux/scripts/e2e.sh                 the crate under test is drishti-linux (the clean-room phase)
    clients/linux/src/atspi.rs          to_node on the core's nodes
    clients/linux/src/atspi_dbus.rs              rewritten as ours (the clean-room phase)
    clients/linux/src/display.rs        whether the session has an X server to fall
                                        back to
    clients/linux/src/grab_x11.rs       ours, new: our own X11 capture rung, proven
                                        against a real X server
    clients/linux/src/input.rs                   rewritten as ours (the clean-room phase)
    clients/linux/src/keysyms.rs                 rewritten as ours (the clean-room phase)
    clients/linux/src/lib.rs            tree_atspi in place of ax, and the platform
                                        the protocol returns
    clients/linux/src/main.rs                    the crate it calls is drishti-linux (the clean-room phase)
    clients/linux/src/monitor.rs                 rewritten as ours (the clean-room phase)
    clients/linux/src/pixels.rs         the constant chunk sizes as as_chunks, and the
                                        16-bit path
    clients/linux/src/portal.rs                  rewritten as ours (the clean-room phase)
    clients/linux/src/portal_dbus.rs    Private mode reads the window, and the frame
                                        says which it is
    clients/linux/src/proc.rs           a process the client may not read is not a
                                        closed one
    clients/linux/src/pw.rs                      rewritten as ours (the clean-room phase)
    clients/linux/src/target.rs                  rewritten as ours (the clean-room phase)
    clients/linux/src/tree_atspi.rs     ax.rs, renamed and rewritten on the core's
                                        tree
    clients/linux/tests/x11_private_guard.rs
                                        ours, new: private mode refuses when the
                                        pid is no longer the target
    clients/linux/tests/x11_root_capture.rs
                                        ours, new: the frame a real X server holds,
                                        read back as pixels
    clients/linux/tests/x11_server_depth.rs
                                        ours, new: a 16-bit screen keeps its colours
                                        through the pixel path
    clients/linux/tests/x11_two_monitors.rs
                                        ours, new: a window 100px inside the second
                                        monitor is 100px inside in that monitor's own
                                        frame, and absent from the first one's
    clients/linux/src/windows.rs        a refusal says what it was waiting for
    clients/linux/src/x11.rs            a refusal says what it was waiting for
    clients/linux/tests/xvfb_e2e.rs     tree::table
    clients/protocol/Cargo.toml        the package is drishti-protocol (the protocol phase)
    clients/protocol/src/bin/schema.rs new: writes the document from the table
                                       (the protocol phase)
    clients/protocol/src/brain.rs      the selection payloads (ca5ca1a); rewritten, one
                                       type per brain payload (the protocol phase)
    clients/protocol/src/client.rs     new: one type per client payload, used by both
                                       ends (the protocol phase)
    clients/protocol/src/common.rs     new: the shared enumerations and shapes
                                       (the protocol phase)
    clients/protocol/src/envelope.rs   new: the frame's JSON, its size limit and the two
                                       dispatchers (the protocol phase)
    clients/protocol/src/error.rs      new: the closed set of refusal codes, and the
                                       document's ten client error codes as a type
                                       (the protocol phase)
    clients/protocol/src/event.rs      new: the registry of 40 event names and their
                                       directions (the protocol phase)
    clients/protocol/src/frame.rs      new: the media header, the frame limits and their
                                       refusals (the protocol phase)
    clients/protocol/src/handshake.rs  new: what may be said before a session exists
                                       (the protocol phase)
    clients/protocol/src/lib.rs        the protocol file's new name and the selection
                                       event names (caa786a, ca5ca1a); rewritten as the
                                       crate's modules and its one table (the protocol phase)
    clients/protocol/src/schema.rs     new: the document, built from the table, with the
                                       envelope's names and branches derived from the
                                       registry (the protocol phase)
    clients/protocol/src/spec.rs       new: the document as data - every payload, its
                                       properties, its events and its examples
                                       (the protocol phase)
    clients/protocol/src/spec_types.rs new: the shape of that table (the protocol phase)
    clients/protocol/src/version.rs    new: the version, the endpoint and the
                                       negotiation (the protocol phase)
    clients/protocol/tests/spec.rs     the protocol file's new name (caa786a), the
                                       selection events (ca5ca1a); rewritten as the
                                       document and the crate held together (the protocol phase)
  The protocol phase is the one place the vendored tree was rewritten rather than read:
  the crate is ours now, one type per payload of protocol/drishti-protocol.v1.json, and
  `clients/protocol/tests/spec.rs` holds the two together - 44 payload definitions, 182
  properties, 50 examples, 40 events, and a field the document does not define refused on
  every payload. The document itself is generated from that table now, so it is no
  longer upstream's text under our name: `cargo run -p drishti-protocol --bin schema`
  writes it, and `clients/protocol/tests/spec.rs` fails if the file and the table disagree by a byte. The
  three client crates stay reference.
    clients/scripts/fake_brain.py                rewritten to start this tree's brain; it imported freefall.config and
                                                 freefall.server, and neither exists
    clients/windows/Cargo.toml                   the crate and its two binaries are drishti-windows and drishti-fixture (the clean-room phase), and its description names Drishti (the rename phase)
    clients/windows/README.md                    the binary it documents is drishti-windows (the clean-room phase)
    clients/windows/packaging/Drishti.wxs        renamed from Freefall.wxs; product, folder and environment names are ours (the clean-room phase)
    clients/windows/packaging/build-msi.ps1      the crate, the binary and the installer names are ours (the clean-room phase)
    clients/windows/packaging/drishti-brain.cmd  renamed from freefall-brain.cmd; it starts drishti.cli (the clean-room phase)
    clients/windows/src/background.rs   the module it names
    clients/windows/src/bin/fixture.rs           rewritten as ours (the clean-room phase)
    clients/windows/src/hooks.rs       an auto-repeat is not a press: a held Esc interrupts
                                       once instead of stopping the session (the input phase)
    clients/windows/src/keys.rs        a hold that ended outside Freefall refuses the batch
                                       by name, so ctrl+s cannot go out as s (the input phase)
    clients/windows/src/lib.rs          the modules it declares
    clients/windows/src/main.rs                  the crate it calls is drishti-windows (the clean-room phase)
    clients/windows/src/tree_win.rs     ours, new: UIA control types, cached
                                        properties, the pattern an action takes, and
                                        the help, ancestor and dialog names
    clients/windows/src/win/grab.rs     ours, new: Windows.Graphics.Capture into the
                                        core's image, and a black frame refused
    clients/windows/src/win/input.rs   `WinInput::observe`: the element's value or name read
                                       before and after an action, so an element line's result
                                       says what changed (the input phase)
    clients/windows/src/win/mod.rs      the modules it declares, and no process-wide
                                        COM apartment
    clients/windows/src/win/monitor.rs the monitor asks the hook thread what is held, and
                                       drops a mouse move once 512 events are waiting
                                       (the input phase)
    clients/windows/src/win/probe.rs   liveness keeps gone, exited, denied and unknown apart,
                                       so an unreadable process is not reported as closed
                                       (the input phase)
  Nothing in this product builds, imports or ships the three client crates; they are
  kept to read, and scripts/engine_ratio.py counts clients/ separately from product
  code for that reason. clients/protocol is the exception: it is ours, and it is the
  Rust side of the contract, so `scripts/engine_ratio.py`'s "reference" line now counts
  our code as reference until the script learns the difference. It has no workflow
  either: the cargo job that would build and test it is not in ci.yml yet, so its tests
  run when someone runs them.
    clients/windows/src/win/uia_glue.rs ours, new: the COM reader, which holds the
                                        apartment its elements live in
    clients/windows/src/win/wic.rs      ours, new: the WIC encoder around
                                        screen::to_bgr24
    clients/windows/src/winlist.rs     a running app with nothing on screen is told it is
                                       running and out of reach, not to start (the input phase)
    clients/windows/tests/brain_platform.rs      rewritten as ours (the clean-room phase)
    clients/windows/tests/e2e_windows.rs the tree's node and tree::table

  Removed from this tree on 2026-12-19: clients/brain/gate (crate freefall-gate,
  eight files, 1,231 lines). It was upstream's first Rust brain part, a port of
  the safety gate's deny and key-combination rules with a 2.2 MB fixture of
  recorded Python verdicts, and nothing here built, imported or shipped it:
  `cargo tree -i freefall-gate` named only the crate itself, no other crate in
  clients/ listed it as a dependency, and no workflow ran `cargo test`, so its
  parity test never ran on a push. Deleted, not rewritten: the gate the product
  runs is the Python one (src/drishti/engine/safety.py with gate_rules.py), and
  a Rust mirror of it is only worth having when there is a Rust brain to run it.
  The deleted crate's src/pyclass.rs had been regenerated in 820c1b6 without
  being added to the list above, so before this removal the record counted ten
  changed files when eleven did. Deleting that file made the count honest again,
  and removing its packages from Cargo.lock made the lock ours, so the list was
  eleven again - the ten that were already there, and the lock.

Idea only, no code: mouse takeover
  Source:  https://github.com/wr-web/openskydive (commit fc4362a4f1d60e9e933a5f11f6c4d4cb8077796f)
  Licence: Apache-2.0
  What we took is the idea, not the code: a real click by the person cancels the
  task, and injected input is ignored. No file in this tree is copied from or
  adapted out of that project, so its licence text is not shipped here. The
  mouse hook that does exist in this tree is freefall's own: the vendored client
  installs WH_MOUSE_LL in clients/windows/src/win/monitor.rs and turns it into
  user events in clients/windows/src/hooks.rs, both under freefall's MIT licence
  above, and both changed since: neither is byte-identical to the pinned commit
  today. Our own hook,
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
                       (src/drishti, clients/ and protocol/). MIT requires that
                       notice to travel with the code it covers, so it sits at the
                       root where the code and the licence are, and this file says
                       what it covers.
  this file            what came from where: the pinned upstream commit, every
                       upstream file we changed, and the two ideas taken without
                       any code. It is a record, not a licence.

Patched upstream files (our changes, not upstream's)
  Every upstream Python file we changed is recorded here, with the commit that
  changed it and the pinned commit it sits on top of. Eleven entries over eight
  files, with each path written as it was when that change landed. The ten Rust
  files we changed, and the protocol document, are listed under "Kept as
  reference" above:

  Four of the commits named below - badeba5, cb4ee2d, 0d7b632 and 07b2f85 - are not
  in this repository. Checked on 2026-12-18 by fetching every branch and running
  `git cat-file -e <hash>^{commit}` on each: none of the four resolves, on main or on
  any of the fifteen branches. They read as commits from the history the tree was
  imported from, before its first commit bcc2890, but that is a reading and not a
  check. What follows from it can be checked: those hashes cannot be resolved here,
  so the line counts beside them cannot be re-derived here either. Each entry still
  names the file its change is in, and that file is in the tree. The other entries
  name commits a reader can open.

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
  4. src/freefall/server/session.py, +6 / -1, from 46efa1f (Drishti engine switch)
     Change: the brain is built through `drishti.engine.select.session_brain_class(
     engine_from_env())` instead of the class name directly, so DRISHTI_ENGINE=ours
     selects our engine and unsetting it restores the vendored one. At that commit
     the default was unchanged: with no variable set, the class returned was the
     vendored SessionBrain. That stopped being true in afa4b34 (2026-12-17), when
     the two Windows runs emptied MISSING_HOOKS and the default moved to ours; the
     line this entry describes is otherwise still in place.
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

  Ported from the tests: the rewrite, module by module
    Upstream modules are being replaced by ours one at a time, with the existing
    tests as the specification and no change in behaviour. Each port is its own
    commit, and a module whose behaviour no test pinned gets the test that pins it
    in the same commit, written from what the module did before it was touched.

    1. src/drishti/audio/vad.py - the energy gate. Already pinned by
       tests/test_engine_utterance.py; tests/test_vad_characterization.py was added
       with the port for the numbers that file leaves open: the room level moving a
       twentieth of the way per quiet chunk, ninety milliseconds of speech to open,
       ten chunks of pre-roll, five hundred of silence to close, the steady-noise
       escape at seven hundred and fifty, the ceiling, and a flush keeping the
       voiced count.
    2. src/drishti/capture/gate.py - the capture gate. Already pinned by
       tests/test_engine_capture.py; tests/test_capture_gate_characterization.py was
       added with the port for the edges: the 96 by 60 thumbnail, the 1.5 point
       threshold, the two second heartbeat, a score equal to the threshold counting
       as a change, and a dropped frame leaving the comparison where it was.
    3. src/drishti/act/__init__.py - upstream's is an empty file, so there was
       nothing in it to rewrite. It carries a docstring for the package now.
    4. src/drishti/update_keys.json - upstream's is a two-field default with no
       keys in it. It is written in our own layout now; the loader reads the same
       two fields, so the bytes changed and nothing else did.
    5. src/drishti/redact.py - the credential scrubber. Pinned by
       tests/test_engine_redact.py, and tests/test_redact_characterization.py was
       added before the rewrite for the three things that file leaves open (the
       eight character floor, the four secret suffixes, the thirteen auth schemes
       beyond Bearer and Basic) and for the principle, in both directions: a
       configured value is scrubbed whatever shape it has, and every shape a
       gateway might echo is scrubbed. The patterns are the behaviour here, so the
       rewrite restructured the module around them and kept them word for word;
       the number below says so rather than pretending otherwise.
    6. src/drishti/catalog.py - the model list. It had no test of its own: the one
       place that touched it stubbed `load` to fail. tests/test_catalog_characterization.py
       was written first, 42 tests against the module as it stood - both vendors'
       parsing and what each drops, the tested list, the address, the two headers and
       the refusals the request makes, the cache's field-by-field trust, the day-long
       freshness rule, the stale fallback and the cache-write failure.

    7. src/drishti/privacy.py - the frame privacy guard. Pinned by
       tests/test_engine_privacy.py, with tests/test_privacy_characterization.py
       added first for the settings those tests run on (the 0.005 per-frame
       tolerance, the two second hold, the 6 px JPEG pad, the 60 by 80 px chrome
       margin), the two ways a guard is built, the counters, and the fact that a
       held frame is a question rather than a failure.
    8. src/drishti/_win32.py - the DPI and input-tag helpers. Only the tag and the
       off-Windows no-op were pinned; tests/test_win32_characterization.py was added
       first for the fallback path nobody had ever run in a test, with the platform
       and the two DLLs faked: v2 tried first, v1 on older builds, a refused change
       accepted when the host is already per-monitor, and the one case that has to
       raise instead of carrying on with scaled coordinates.
    9. src/drishti/instant.py - the instant grammar. Pinned by
       tests/test_engine_instant.py for what each phrase becomes, with
       tests/test_instant_characterization.py added first for the numbers it runs
       on and the edges that follow from them: the fifteen second repeat window,
       the 120 px notch, the notch and page maximums (refused past the limit rather
       than clamped), the 60 character app name, a page being 85 percent of the
       frame, and a frame with no size being an error rather than an empty plan.
   10. src/drishti/capture/ring.py - the frame ring. Pinned by
       tests/test_engine_capture.py for its shape; tests/test_ring_characterization.py
       was added first for the half those tests never touch, which is the waiting:
       a reader woken by `notify` with no new frame, the poll path for a predicate
       that becomes true on its own, a waiter that returns or times out leaving
       nothing registered, a burst waking once, and a captured stamp of the wrong
       type falling back to session time.
   11. src/drishti/audio/utterance.py - what a recording asks for. Pinned by
       tests/test_engine_utterance.py for its shape; tests/test_utterance_characterization.py
       was added first with real sentences rather than invented ones: English, Hindi
       and mixed Telugu-English stops and tasks, the noise tags, the polite words
       around a stop, and one decision worth knowing - the stop list had no Telugu in
       it, so "ఆపు" and "రుకో" were treated as ordinary speech while the Hindi "रुको"
       was a stop. Pinned as it was and reported rather than fixed by the port; the
       decision was taken afterwards, and the Telugu words are stops now, with a
       negative ending ("ఆపకండి", do not stop) still not one
       (tests/test_stop_words_in_his_languages.py).
   12. src/drishti/clock.py - the session clock and the per-action clocks. Pinned by
       tests/test_engine_clock.py for every clock, the headers fallback, the rounding,
       the dash for a missing mark and the shape of the dict, so no characterization
       pass was needed; the rewrite turned eight near-identical expressions into one
       table of which two marks each clock spans.
   13. src/drishti/redact.py, second pass - the floor, written down so nobody spends a
       run on it again. Every pattern was respelled (character classes reordered,
       quantified atoms in non-capturing groups, the scheme alternation built from a
       tuple) and checked against tests/corpus/redact_corpus.json: 1006 inputs built
       from a grammar of header, query, shape, credential and near-miss cases, with
       the output recorded from the module before the respelling, replayed by
       tests/test_redact_corpus.py which names the input that catches any difference.
       The number moved 43.3 to 41.9 and stopped there, because what remains is the
       literal data - thirteen auth scheme names, twelve token prefixes, the query and
       header parameter names. Those are what is matched, not a spelling of it.
   14. src/drishti/open_links.py - the address rules. Pinned by
       tests/test_engine_platforms.py; tests/corpus/open_links_corpus.json was recorded
       from the module before the rewrite and replayed by tests/test_open_links_corpus.py:
       60 names and addresses, domains with paths, ports and bundle identifiers, the
       schemes that must be refused, mailto with and without fields, spaces, bad percent
       escapes, unicode and the near-miss hosts that only look like domains.
   15. src/drishti/decide/local.py - the decider that answers without a model, and the
       one whose verdict stops a line. Pinned by tests/test_engine_decide.py for what
       each kind of question gets; tests/corpus/decide_local_corpus.json was recorded
       from the module before the rewrite and replayed by tests/test_decide_local_corpus.py:
       47 sentences across plain, shouted and questioned commands, Cyrillic and Greek
       letters drawn like Latin ones ("Send" with a Cyrillic S and e), zero-width and
       soft-hyphen insertions, the Spanish "pagó" (paid) that must not read as the
       payment word, whitespace, empty input, emoji and the mild verbs, with the answer
       all six pure functions gave for each. The rewrite is the readings spelled out:
       the four ways a line is read are built in one place, in the order they are read,
       and the risk check walks them instead of restating the four.
   16. src/drishti/app_notes.py - the per-app notes. Pinned by
       tests/test_engine_app_notes.py for the store (the caps, the atomic write, a broken
       file meaning no notes, a hand-edited file cut to the caps);
       tests/corpus/app_notes_corpus.json was recorded first and replayed by
       tests/test_app_notes_corpus.py: 21 names through app_key, 8 running pairs through
       shown_name_hint, and 22 refusals through the two checkers with each error's own
       words. The rewrite moves the reading of a stored file into two named steps (one
       list of notes cut to the caps, one apps table cut to the caps) and the lookup of a
       stored name into one helper the three callers share, so the lock, the temp file and
       the atomic replace read as one thing each. The constants, the caps and every
       refusal's wording are unchanged.
   17. src/drishti/engine/live/agent.py, second pass - the session class. Part one took
       the module's five pure functions (voiced, diff_box, the trailing group, the escaped
       check and act_failed) with 211 recorded answers; this takes the class around them.
       tests/corpus/live_agent_class.json was recorded first, by
       scripts/record_live_agent_class.py, and is replayed by
       tests/test_live_agent_class_corpus.py: ten frame-gap situations (speaking, a tool
       running, a call still going, idle, a slow backend, the 0.05 frame rate floor, a long
       idle gap, no gap at all), two summaries field by field, the audio queue's 500 chunk
       limit, and the ref keys in order. The rewrite hands each event kind to its own named
       handler through one table instead of a chain of elif branches, names the two
       constants the class was reading as literals (the queue size and the frame rate
       floor), and says the pacing rule once.
   18. src/drishti/engine/live/agent.py, third pass - the tool plumbing. The tool
       handlers, _tool's bookkeeping, _reply and _resolve_line. tests/corpus/live_agent_tools.json
       was recorded first, by scripts/record_live_agent_tools.py, and is replayed by
       tests/test_live_agent_tools_corpus.py: eleven lines through _resolve_line, each tool
       handler's answer with what it emitted and asked the resolver, and what _tool records
       and replies for a known tool, an unknown one and one with bad arguments. The rewrite
       splits the handler table out of _tool, names the two halves of a resolved line
       (@-targets, then the raw-coordinate rule), and says the cancel path as it is: a
       cancel the user asked for is passed on, one they did not ask for is answered first.
       One behaviour is pinned as it stands - a bare "ok" status counts as a failed line.
   19. src/drishti/draw.py, first pass - the grammar's helper layer. tests/corpus/draw_corpus.json
       was recorded first, by scripts/record_draw_corpus.py, and is replayed by
       tests/test_draw_corpus.py: 45 lines through the command parser (every shape and ink
       verb with and without options, element refs, quoted text with commas and escapes,
       unicode, id, colour, keep, icon, width, speed, straight, erase by id and by box,
       clear, three forms of answer, and the refusals - missing geometry, letters for
       numbers, a colour that is not one, a line collapsing to a point, a box off the
       screenshot, a step outside 1-99, ink with no moves, prose that must not become a
       command), plus format_line, to_frame, base_verb, is_legacy, text_of, the token
       splitter, the unquoter, the link stripper, the secret-question test and a DrawBudget
       run. This pass rewrote the helper layer: the token splitter with the separator step
       named, the number bounds named, the text check split into a card path and a one-line
       path, and the options check with the colour rules as one function that says what it
       refuses. format_line came next and is now built from its parts: the geometry the
       client reads, the words, and the options in a fixed order. The last pass took parse
       and to_frame: parse is now the sequence it always was (the step count, the leading
       ref or numbers, the text, the options, then the shape) with the geometry as its own
       function that says why a set of numbers does not fit the screenshot, and to_frame
       names the two scalings it does, places and ink moves, the second one keeping the
       endpoint-by-endpoint rule that stops a path drifting outside the frame.
   20. src/drishti/engine/point/dexter.py, first pass - the pure answers under the client.
       tests/corpus/dexter_pure.json was recorded first, by scripts/record_dexter_pure.py,
       and is replayed by tests/test_dexter_pure_corpus.py: 16 server URLs (userinfo, a
       query, a fragment, the wrong path, the wrong scheme, no scheme, IPv6), 9 hosts, 5
       cleartext checks, 4 lit-region images, two pacing traces including the press-twice
       path, 4 summaries and 2 cursor positions. The rewrite named the median once, said
       why the URL check that names no part of the URL comes first (a URL may carry a key),
       and split the pacing's take() into the two cases it already had instead of one
       conditional expression. The frame path followed: tests/corpus/dexter_frames.json,
       recorded by scripts/record_dexter_frames.py, holds 25 encodes (three images, two
       capture rects, four cursor positions, one with the cursor drawing off) with each
       byte count and SHA-256 - the bytes are the behaviour here - and two decodes, one
       with a guard that has to see the frame. _encode now says the three things it does
       (crop, cursor, JPEG) and the arrow is one function; _source says why the guard runs
       before the decode. The session followed: tests/corpus/dexter_session.json, recorded
       by scripts/record_dexter_session.py against a scripted socket (the same fake the
       handshake tests use, only the socket faked), holds five sessions - complete,
       impossible, actions for another session, an unexpected message mid-session, and a
       client that refuses the line - with each status, detail, step count, line list,
       message count and capture rect. The handshake moved into _handshake(), which is now
       the whole of config, view, warmup and session begin with every refusal that ends a
       session before a click; a server row is turned into observation state by one
       function. The step loop's own pacing is untouched and is the last piece.
  Where the upstream code still is, measured on this tree
    The list above is what we changed and what we have rewritten. It is not the
    whole of what we took: the rename out of the vendored tree moved the upstream
    brain into src/drishti rather than out of the product, so the tree still
    carries upstream code in three forms.

    * 60 of the 314 Python modules under src/drishti carry upstream code at 50
      percent or more, and 8 of those at 90 percent or more. Measured as ten-token
      shingle containment against the pinned commit's Python source, package
      __init__.py files not counted. Measured on 2026-12-21 at `a4951c86`;
      `python scripts/engine_containment.py --upstream <checkout> --list` prints the
      share for every module, so any single one can be checked instead of taken from
      a sentence here.
    * No Python file under src/drishti is byte-identical to the pinned commit. The
      four files that were (audio/vad.py, capture/gate.py, act/__init__.py and
      update_keys.json) are the first four of the port.
    * The list above is the whole of it: every file under clients/ that differs from
      the pinned commit is named there, and the ones it does not name are unchanged -
      today .gitignore, deny.toml, rustfmt.toml, core/fixtures/frame.jpg and
      linux/fixtures/gtk_fixture.py. No source file is untouched, and the list is
      asserted against the tree by `tests/test_documented_provenance.py` rather than
      counted here, because a count in prose went stale for weeks and said this tree
      was 74 of 84 upstream's when it was not. protocol/drishti-protocol.v1.json began as the
      pinned document, renamed with nothing else changed (88cda93), then took our
      own name in its ids (ae29ec6), the selection events (9d89213), the confirm
      fields (2e871cf) and the focus fields (4f4b30d), so it is no longer the
      pinned bytes.

    Those counts are a record of the tree that ported the first four, not a claim
    about the commit you are reading: they fall as each module is rewritten, and
    this section is rewritten with them. The file-by-file truth is a tree diff
    against the pinned commit, and the number above is produced, not asserted:

      python scripts/engine_containment.py --upstream <checkout of the pinned commit>

    It prints the count at 50 and at 90 percent, the files still byte-identical, and
    with --list every module with its share, so two runs are comparable and anyone
    can check the sentence above.

    Not re-derived since. The script reads `tokenize.FSTRING_START`, which needs
    Python 3.12, and the only run available on 2026-12-18 was a copy patched for
    3.10: it gives 219 modules, 63 at 50 percent and 15 at 90 at `3ca80b4`, and 172,
    75 and 32 at `1f16cb4`. Those are not the 176, 70 and 18 above, so treat the
    numbers in that bullet as inherited rather than checked, and re-run the script
    on 3.12 before quoting them.

  How this list is checked: a tree diff against upstream at the pinned commit. A
  `git log` over the derived tree cannot see a patch that was already in the tree
  when the baseline commit was made, which is how an earlier version of this list
  came to have two entries instead of three. The diff is the source of truth; the log
  is only a convenience.

Our code: what is not upstream's. src/drishti holds our task splitter, the file
builder, the speech backends, the free-model list, the command line, the install
and run scripts and the Windows notes, and part of that same tree is still
derived from upstream as recorded above.

The command grammar: what is still upstream's, and why

src/drishti/engine/commands.py was rewritten against a corpus of the old module's
own answers rather than against a reading of it: tests/corpus/commands_parse.json,
recorded by scripts/record_commands_parse.py and replayed by
tests/test_commands_parse_corpus.py, which covers 99.25 percent of the module's
statements and 98.5 percent of its branches. Its share of upstream text fell from
38.4 to 28.7 percent over seven commits, measured by
scripts/engine_containment.py --upstream <checkout of the pinned commit>.

What is left is not prose. Of the 935 non-blank lines in the file, 304 still
appear verbatim in the upstream module, and 54 of those are longer than 40
characters. Those 54 are:

  11  the grammar's own vocabulary - the sets and dicts that name the verbs and
      their aliases (POINTER, STRING_VERBS, MUTATING, COORD_VERBS, NAME_KEYS and
      the rest). A verb renamed or respelled is a different language for the
      model and a different command for the client.
  12  constructions whose keys are the client protocol - the argument dicts a
      Command carries ("x", "y", "w", "h", "button", "count", "key", "modifier",
      "op", "text"). The client reads those names; renaming one is a behaviour
      change on the other side of the pipe.
  10  the refusal strings, which the corpus asserts word for word and a person
      reads on screen, such as "press #N takes no options; use coordinates for
      right or multiple clicks".
   5  public signatures other modules call.
  13  one-line guards and expressions whose shortest correct form is the same
      statement, such as "return space if space in COORDINATE_SPACES else PIXELS".
   2  comments and one docstring, rewritten in the last commit of the series.
   1  a regular expression that is the behaviour it checks.

The other 250 shared lines are shorter than 40 characters: braces, decorators,
imports, "return None", single-word table rows, and guards of the same shape as
the thirteen above.

Everything else in the file is ours: the docstrings, the split into helpers, the
comments, and the reason each line is refused or accepted. Three lines in it are
unreachable and are kept as they are rather than deleted inside a rewrite - the
click-count bound, the dispatcher's final "return None", and the circle radius
conversion in grid_to_frame, which a circle never reaches because a drawing verb
is converted by draw.to_frame first.

Speech model, fetched not bundled: swanada
  Source:  https://huggingface.co/gnumanth/swanada
  Revision: 849466cdcac47dcd68c244f3143deb5f257c618b (pinned in src/drishti/voice/swanada.py
  with a SHA-256 per file)
  Licence: MIT (the model card states it; the runtime is the `swanada` package on
  PyPI, same licence)
  What we use: the Telugu and Hindi Conformer-CTC INT8 weights, one file per
  language, 185,992,342 bytes each, downloaded on first use and hash-checked
  before they are renamed into place. No weights are in this repository or in
  the installer.

OCR language data: tesseract's Fast packs
  Source:  https://github.com/tesseract-ocr/tessdata_fast (main)
  Files:   eng.traineddata, hin.traineddata, tel.traineddata, and its LICENSE
  Licence: Apache-2.0, reproduced in full at src/drishti/structure/tessdata/LICENSE
           and named in NOTICE. Apache-2.0 does not require a notice file and
           upstream publishes none, so none is carried.
  What we use: the three files byte for byte, unmodified, inside the package
  (src/drishti/structure/tessdata), shipped by all three PyInstaller specs and by
  the wheel. Sizes and SHA-256 per file are in that folder's README.md and pinned
  in scripts/fetch_tessdata.py; `python scripts/fetch_tessdata.py --check`
  re-verifies them. We did not retrain, edit or repackage a pack: the accuracy
  numbers in src/drishti/structure/ocr.py and evals/indic_ocr/RESULTS.md belong to
  these exact files.
