# Our own Windows client: the smallest one that is ours

Status: plan. No code beyond the changed-rect algorithm.

## What "ours" has to replace

The brain is already ours: task splitter, file builder, speech backends, indicator, free-model list. The vendored part is the Rust Windows client: WGC capture, UIA reading, SendInput drive mode, PostMessage background input - roughly 4.7k lines of Rust plus its tests.

## The smallest own client

One process, one language, no Rust:

| Piece | Smallest choice | Lines (estimate) |
|---|---|---|
| Capture | Windows.Graphics.Capture via the `winrt`/`winsdk` Python bindings, D3D11 staging readback, JPEG via Pillow | 250 |
| Changed rect | `drishti.changed_rect`, already written and tested | 80 |
| UIA tree | `comtypes` against UIAutomationCore, cached properties, control view, password values never read | 400 |
| Drive input | `SendInput` via ctypes, per-monitor DPI v2, virtual-desktop normalisation | 250 |
| Background input | UIA Invoke/SetValue first, PostMessage second, focus never stolen | 250 |
| Protocol | WebSocket client speaking `protocol/drishti-protocol.v1.json` | 300 |
| Indicator | already written (`drishti/indicator.py`) | 0 |
| Packaging | PyInstaller one-folder build, no installer needed | 60 |

About 1,600 lines in this repository under `src/drishti/client/`, no separate crate.

## Order, and how each piece is proven without his machine

1. **Protocol conformance harness** (Linux, CI) - DONE. `src/drishti/harness.py` plus `tests/test_harness_protocol.py`: session.create, JPEG frames with the `>BdI` header, `input.text.append`, answering `computer.commands`. It proved one utterance becoming two tasks that both run to done, against the real brain.
2. **Changed rect** (done). Pure function, 7 tests, Rust twin in `patches/windows-changed-rect/`.
3. **Capture** (windows-latest runner). Draw a fixture window with known colours, capture it, assert the pixel at a known point. Free GitHub Actions runner, no laptop.
4. **UIA tree** (windows-latest runner). Same fixture: a button, a text field, a password field. Assert all three are found, the password value is never read, and boxes are physical pixels at 150% scaling.
5. **Drive input** (windows-latest runner). Type into the fixture field, read it back through UIA.
6. **Background input** (windows-latest runner, best effort). Invoke the fixture button with the window unfocused; assert the click landed and the foreground window never changed. Most likely to need the real machine; will be labelled so. Written as `tests/test_background_windows.py`: two Tk processes, the target behind the window a person is using, and the product held to its own three answers - a `posted` click that did nothing, or a focus that moved while the report said it did not, fails it.
7. **Swap** (his machine). `drishti run --client ours` beside the upstream client, same brain, same three tasks; compare steps and failures. Only then does ours become the default.

## What stays unprovable from here

Anything needing a real desktop session: focus behaviour, UAC and the secure desktop, per-app quirks, whether a click lands on the right pixel in a real app. Each needs either a Windows CI runner or one run on his laptop, and the list above says which for each.

## The honest trade

Replacing the Rust client is about two weeks and, in its first version, weaker than what is vendored: fewer capture edge cases, no multi-monitor history, no e2e suite. The reason is ownership, not capability. The reason for this order is that steps 1-2 make the rest provable off his machine.
