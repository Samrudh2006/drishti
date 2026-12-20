# Desktop verb evidence

20 December 2026, Ubuntu 24.04, X11/Xvfb, Python Linux actor and explicitly named dispatcher tests from source. These are not tests of a shipped executable, a live model, Windows, or Wayland. Positive desktop tests used a bare Xvfb display with no window manager. The separate Xfwm failure is below. Mousepad 0.6.1 is unmodified; the tests supply only document text. GTK cases use a separate test-created application whose own callbacks, text, adjustment values or pixels are evidence. A passing call, protocol acknowledgement or generated plan by itself is not a proof.

**35 registry rows: 10 PROVEN ON A REAL X SERVER, 11 PROVEN AGAINST A FIXTURE, 14 UNPROVEN. Windows: all 35 UNPROVEN.** A measured actor operation only proves its tested lane, not full planner or package behavior. In particular, an actor-only conditional wait does not promote a wait the client rejects. Timings are single observations, not latency claims: Mousepad times are command invocation to read-back unless stated otherwise; GTK times are actor/dispatcher wall time unless stated otherwise.

| Registry row | Linux X11 disposition | Independent observation, or what would prove it | Windows |
| --- | --- | --- | --- |
| `move` | PROVEN AGAINST A FIXTURE | The pointer started elsewhere; GTK then saw motion at the intended coordinate and X reported the matching final point. Actor call rounded to 0 ms, not a claim of instant UI delivery. | UNPROVEN |
| `click.left` | PROVEN AGAINST A FIXTURE | The actual GTK Save callback fired; actor call ~1 ms. | UNPROVEN |
| `click.right` | PROVEN ON A REAL X SERVER | Mousepad opened its context menu, with Paste exposed as showing in AT-SPI (~86 ms). The GTK repeat-guard test separately saw one button-3 press, one menu, no duplicate left press. | UNPROVEN |
| `click.repeat` | PROVEN ON A REAL X SERVER | `click … x2` selected the whole word `bravo` in Mousepad (~21 ms); the GTK guard test independently saw two left presses and one double-click event. | UNPROVEN |
| `double` | PROVEN ON A REAL X SERVER | `double X Y` selected `bravo` in Mousepad (~21 ms); in the GTK guard test it was one dispatched gesture, two physical presses and one GTK double event. The separate subsequent same-control press was blocked, and GTK recorded no third press. | UNPROVEN |
| `drag.two-points` | PROVEN ON A REAL X SERVER | Dragging across `alpha` selected precisely that text in Mousepad (~170 ms). The separate GTK check also read rendered pixels along the held stroke (~169 ms actor time). | UNPROVEN |
| `drag.stroke` | PROVEN AGAINST A FIXTURE | GTK received one held stroke through the four specified points in order and drew dark pixels along each of the three segments (~363 ms actor time). | UNPROVEN |
| `scroll.down` | PROVEN ON A REAL X SERVER | Drishti's no-key instant grammar matched exact `scroll down`, and its actor moved Mousepad's own scrollbar adjustment from 0 to 234.544 px at the first independent check (~2 ms). This is not a simulated action or an end-to-end model trial. | UNPROVEN |
| `scroll.up` | PROVEN ON A REAL X SERVER | The reverse actor command decreased that Mousepad adjustment from 234.544 px to effectively 0 at the first independent check (~21 ms); it need not settle before this read. | UNPROVEN |
| `scroll.sideways` | PROVEN AGAINST A FIXTURE | The GTK horizontal adjustment rose from 0 to 34.2 at the first fixture event (~2 ms). | UNPROVEN |
| `hold.mouse` | PROVEN AGAINST A FIXTURE | GTK saw motion with button 1 held and its release at the second point; component actor calls rounded to 0–1 ms, not a gesture timing. | UNPROVEN |
| `type.ascii` | PROVEN AGAINST A FIXTURE | The entry changed to `hello`, independently witnessed by GTK (~760 ms including actor read-back). | UNPROVEN |
| `type.shifted` | PROVEN AGAINST A FIXTURE | GTK independently recorded exact mixed-case `Hello World` (~843 ms). | UNPROVEN |
| `type.non-ascii` | PROVEN AGAINST A FIXTURE | GTK independently recorded exact Telugu `నమస్కారం`, using the paste fallback (~1,697 ms). | UNPROVEN |
| `press.key` | PROVEN AGAINST A FIXTURE | Return invoked the entry's actual activate callback (~51 ms actor time). | UNPROVEN |
| `press.chord` | PROVEN ON A REAL X SERVER | Ctrl+A selected the entire seeded Mousepad document, independently read via its AT-SPI selection (~51 ms). The GTK test separately verified replacement of selected text. | UNPROVEN |
| `hold.key` | PROVEN AGAINST A FIXTURE | With Shift held, the next key changed the GTK entry from `ab` to `abA`; the press took ~50 ms, not the duration of the whole hold sequence. | UNPROVEN |
| `wait.ms` | PROVEN AGAINST A FIXTURE | Client-dispatched `wait 300` took ~311 ms and two independent GTK Save callbacks bracketed it at least 300 ms apart. Monotonic timestamps, not the client acknowledgement, establish the delay. | UNPROVEN |
| `wait.window` | UNPROVEN | Verify the client returns only after a separately launched fixture window maps; on bare Xvfb the raw actor did so (~603 ms, independent GTK map event), but the client refused, and the actor also timed out under Xfwm. | UNPROVEN |
| `wait.text` | UNPROVEN | Verify the client returns after, not before, the application independently sets and displays text; direct actor did so on bare Xvfb (~1,626 ms, independent GTK timestamp), but the client refused. | UNPROVEN |
| `wait.enabled` | UNPROVEN | Start with a numbered grey control, wait through the client, and assert it returns only after both the app and raw AT-SPI show the transition; direct actor returned early and the client uses the same unsupported conditional-wait dispatch. | UNPROVEN |
| `open` | PROVEN ON A REAL X SERVER | The actor started the unmodified Mousepad, found its titled X window, and `xprop` independently read that title (~552 ms); the same actor launch fails to discover the window under Xfwm. | UNPROVEN |
| `run` | UNPROVEN | Send a command through the client and independently observe its expected effect in another application; the off-screen shell stdout check does not establish a desktop result. | UNPROVEN |
| `read` | UNPROVEN | Independently seed a file and verify the client exposes the full returned text in its visible transcript; a raw actor file round trip is only off-screen evidence. | UNPROVEN |
| `write` | UNPROVEN | Send a write through the client and open the result independently in an editor to verify its exact contents; the raw actor file check is off-screen evidence. | UNPROVEN |
| `clipboard.write` | PROVEN ON A REAL X SERVER | `xclip` read back the exact marker from the X clipboard (~6 ms); Mousepad separately pasted it and showed the same text in its buffer. | UNPROVEN |
| `clipboard.read` | PROVEN ON A REAL X SERVER | Mousepad copied its selected document; `xclip` independently checked the exact contents and the actor read back the same text (~4 ms actor read). | UNPROVEN |
| `press.element` | UNPROVEN | Send a numbered `press #N` through a live table and show the named fixture control's own callback fired; a direct `--click-name` comparison result is a different entry point. | UNPROVEN |
| `type.element` | UNPROVEN | Send `type #N` through a live table and independently read the resulting text in that numbered control rather than a neighboring control. | UNPROVEN |
| `focus.element` | UNPROVEN | Send `focus #N` and see the corresponding window control acquire focus in the independent accessibility or widget state. | UNPROVEN |
| `ink` | UNPROVEN | Draw and clear a shape through the overlay lane, then independently compare the desktop pixels at its intended bounds. | UNPROVEN |
| `inspect` | UNPROVEN | Send a region from a captured window and independently verify the dimensions and pixels of the resulting crop. | UNPROVEN |
| `copy` | UNPROVEN | Copy a marked region and read the saved pixels back to verify the exact requested rectangle. | UNPROVEN |
| `sheet` | UNPROVEN | Use an authorized test sheet and verify the exact new cell content independently of the command acknowledgement. | UNPROVEN |
| `doc` | UNPROVEN | Use an authorized test document and verify the exact appended paragraph independently of the command acknowledgement. | UNPROVEN |

The grammar also lists `say`, `done`, `note`, `task` and `point` separately from these desktop capability rows. This audit does not claim any new result for voice, task bookkeeping or overlay output.

## Reproduced defects (not fixed here)

### Linux window discovery misses reparented applications under Xfwm

In a separate Ubuntu 24.04/X11 run **with Xfwm**, the direct actor call `wait window "Drishti delayed window"` timed out at **10.068 s**. Xfwm's `_NET_CLIENT_LIST` already contained real client `0x8000cd`, which `xprop` identified as `Drishti delayed window`; `xwininfo` gave its unnamed parent as `0x200282`. The root children returned by the actor included `0x200282`, not its titled client. `open "mousepad"` launched the editor but returned after **3.011 s** with no window handle; `_NET_CLIENT_LIST` and `xprop` independently identified Mousepad client `0xa00007` inside unnamed parent `0x20034a`. The GTK parent window followed the same pattern (`0x800003` in `0x2001e8`). Those IDs are from this run, not permanent IDs.

`LinuxActor._windows()` enumerates the root's mapped children. Under this reparenting WM that yields the decoration frames, not the titled clients. Check `_NET_CLIENT_LIST` when available, or find the client below the frame via XQueryTree. Repeat the checks across supported WMs before making a Linux-wide claim. The earlier four-product comparison already used Xfwm and pre-focused its fixture. Its by-name callback test does not use titled-window discovery; the other three products' discovery paths were not tested.

### The client refuses conditional waits before reaching the Linux actor

Against the GTK fixture, actual Drive `Dispatcher.run` returned `bad_command` for `wait window "Drishti delayed window"` in **0.6 ms** and `wait text "fixture has arrived"` in **0.9 ms**, before either independent GTK event. The dispatcher checks for `actor.wait`, but forwards successful requests to `actor.run`; LinuxActor exposes the implemented conditional wait through `run`, not a separate `wait` method. The same predicate covers `wait enabled #N`. Verify all three through the same dispatch route before promoting them. The timed `wait 300` follows the distinct working timer branch.

### Direct `wait enabled` reports success before the control is enabled

On bare Xvfb, `wait enabled #4` returned in **283 ms**, **1,282 ms before** the GTK fixture independently enabled `Late`. Direct `org.a11y.atspi.Accessible.GetState` returned `(1107298304, 0)` (`0x42000800`) before and `(1124075776, 0)` (`0x43000900`) after: bits 8 (ENABLED) and 24 (SENSITIVE) were both clear before and both set after. Drishti's element table returned `enabled=True` both times. GTK also separately logged the initial disabled state and the enable callback. The toolkit did report the change; Drishti's Linux AT-SPI record currently fills `enabled=True` without reading these bits. No implementation change is in this patch.

## Run the checks

Use a fresh disposable X11 session with Python GTK3/GI Cairo, Pillow, XTest, a session D-Bus/AT-SPI service, `gdbus`, `xprop`, `xclip`, `python3-pyatspi`, and Mousepad. The existing registry tests validate coverage, not window effects. Known wait defects are reported as expected failures only when the observed behavior matches the defect.

```sh
dbus-run-session -- xvfb-run -a python -m pytest -s \
  tests/test_verbs_on_a_real_window.py
dbus-run-session -- xvfb-run -a python -m pytest -s \
  tests/test_verbs_in_mousepad_x11.py tests/test_verbs_repeat_x11.py \
  tests/test_verbs_registry.py tests/test_repeat_key_is_the_control.py
```
