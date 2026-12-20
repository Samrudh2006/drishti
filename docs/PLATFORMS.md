# What works on which platform

Drishti ships on Windows and on Linux. Windows ships as an installer; Linux ships as
a tarball whose own `install.sh` puts it in your home directory, and `docs/LINUX.md`
is the install page. The Linux column is proved on a real X server with a real
accessibility bus, and the artifact is installed into a throwaway home and driven
there before a release is published. macOS has code that a Mac has run: the `macos` job in `ci`
executes the parts of it that need no grant; it passed at `7028e21` and has been red since `c94b2f5`, where a test hook that reads `session.config` met a stand-in session with no `config`. That is a harness bug, not a macOS one, and the affected hook is [`pytest_sessionfinish` in `tests/conftest.py`](../tests/conftest.py); [issue #7](https://github.com/Samrudh2006/drishti/issues/7) tracks its fix. What no
runner has done is drive a real Mac's accessibility tree or post input to it,
because both need grants a person gives in System Settings and a runner has
nobody to click them - so nothing below about reading or acting on a Mac is a
claim that it works.

The point of this page is that a build should not look complete and quietly do
less. Where something is missing, it is missing in the product too: the client
offers only the modes it can carry out, and a step that cannot run refuses with a
sentence instead of doing nothing.

| | Windows | Linux | macOS |
|---|---|---|---|
| List displays, cursor position | yes | yes, XRandR | code (Quartz), never run |
| Capture the screen | yes | yes, mss; proven under Xvfb. The Python client a Linux package installs captures it live, once a second, and a typed instruction is planned from that frame - `tests/test_client_captures_the_screen_linux.py` runs the real client and the real brain against a real GTK window and asserts the plan is written in the frame's own coordinates | code (ScreenCaptureKit, mss), never run |
| Move the pointer, click, wheel | yes, SendInput | yes, XTest; a click fires a real control's own callback in a test | **no backend** |
| Press named keys | yes | yes, XTest | **no backend** |
| Type ASCII text | yes | yes, XTest | **no backend** |
| Type text that is not on the layout (Telugu, emoji) | yes, Unicode key events | yes, by pasting it: a non-ASCII keysym types nothing on this server, so the text goes on the clipboard, the paste key is sent, and the clipboard is handed back afterwards | **no** |
| Read elements (accessibility tree) | yes, UI Automation | yes: the AT-SPI tree becomes the same numbered vocabulary - role, name, box and actions - proved on a real GTK window with a button named Save and its box. Actions are inferred from the role rather than asked for: `Action.GetActions` once per node killed the test application. The session reads it in a run as well as in a test: the reader was gated to Windows until 19 December, so `structure/atspi_linux.py` had never been called by a session | code (AX), never run |
| Press a named element | yes, and the control is asked to press itself first: `--click-name` invokes the element's own UI Automation `InvokePattern`, which takes no pointer, no keys and injects nothing; a control that publishes no pattern falls through to pressing its centre through the input lane. **Neither path is proved to land a press on a real control yet**: the invoke is proved only against fake controls, and the fall-through's real-window test (`tests/test_background_windows.py`) failed on the last Windows run that reached it (`e961448a`: `posted 3 messages`, the button never acted). The client's own click check records 0 presses on a real Notepad window. The control is found by name in a fresh walk, so two controls sharing a name resolve to the first one walked | yes, by the same path as Windows, minus the invoke: the session reads the AT-SPI table, the line names a control, and the client presses that control's centre through the input lane it already has. `drishti-client --click-name Save` does it from the installed tarball, on a real GTK window and on gedit, where the application's own callback and the saved file are the evidence. The AT-SPI action interface exists and is not wired yet, so on Linux the invoke answers "not wired on this desktop" and the pointer is used | code (AX), never run |
| Read a text field back after typing | yes, UI Automation | yes, AT-SPI through `gdbus`; text typed into a real GTK entry is read back in a test | code (AX), never run |
| Floating indicator (the pill) | yes | yes, a depth-32 override-redirect X window the pill's own BGRA buffer is blitted into; proved by reading the pixel back out of the window. Not yet wired to the client's talk loop | no |
| Global hotkey | yes, low-level keyboard hook | yes, a passive grab on Ctrl+Alt+Space (XGrabKey); the grab delivers the chord to us and to nobody else, so those keys do not reach the focused window while it is held. Not yet wired into the client's talk loop | no |
| The driving border | yes | yes, a Tk window on X11 | untested |
| Generate files (pptx, docx, xlsx, png, video) | yes | yes; a 36 KB .docx from the installed wheel is checked in CI | untested |
| Voice in, speech out | yes | yes, portable (sounddevice, the same providers) | untested |
| Phone tunnel | yes | yes, portable | untested |

Where the Windows column's evidence comes from, because a green job is not the same as a
proof: the `windows`, `windows-312` and `windows-313` jobs all install the `uia` extra, so a
green on any of them is evidence about this row. The two version jobs installed `.[dev]`
without it until 20 December, where the walk skipped - and `tests/conftest.py` fails a
Windows run that skips a `windows` test, so neither of those two could be green while it
did. `tests/test_element_helper.py` proves the transport half on any machine; what only
Windows can prove is the walk itself.

Reading elements is one row to read twice: what comes back is what the window's toolkit
publishes. A window whose controls Windows names (Win32, WinForms, WPF, Qt, Chromium)
comes back with those names; a toolkit that publishes none comes back as boxes with no
words. Tk 8.6 is that second case - it implements no MSAA and no UI Automation provider at
all, so every widget is in the tree with a correct box and an empty Name, AutomationId and
HelpText - and "click Save" cannot resolve in such a window for any client, ours or
anybody else's. The reader counts the controls it could not name, and a line that names
one says the window publishes no names instead of saying the control is not on the screen.
`tests/test_element_helper_windows.py` proves both halves on the runner: a WinForms window
whose button Windows names comes back named through the helper, and the Tk window comes
back as boxes with a matching count.

Two boxes, two spaces. Every element the client lists carries its box in the frame
it was read from - the space the table's own decisions are made in - and separately
the box in screen points that the app published through AT-SPI's Component
interface, which is what a pointer could be sent to. Linux keeps both, as Windows
does. The frame box is proved against a real GTK window. The screen box is proved
against a scripted AT-SPI bus that returns the extents a real app would; those same
extents are known to arrive from a real GTK app over a real accessibility bus,
because the frame box is built from them there, but the field that keeps them has
not been read back from a live desktop yet - the end-to-end harness that would do
it runs here and is one fixture fix away. Neither is proved on a real
multi-monitor desktop, and that is the part to be careful about: there
the screen box carries the second monitor's origin, and an origin read wrongly
would put every box in the right place on one monitor and the wrong place on the
other. Settling it needs either a real two-monitor desktop or an Xvfb with RANDR
at two outputs and different scales. Pressing does not depend on it: a press goes
through AT-SPI's action interface on the object, not through a pointer coordinate,
so the screen box is a record of where an element is rather than the thing that
makes it clickable.

Two monitors, and where the proof stops. The capture path is proved against a real
two-monitor X server: a screen with two RandR monitors defined, a window 100px inside
the second one, and the frame taken from the second monitor's own region holds that
window 100px in, while the frame from the first monitor does not hold it at all. That
is the arithmetic a wrong origin breaks, and it is a test rather than a claim. Two
things are not proved and should not be read as proved. The accessibility extents half
- a real app on the second monitor publishing a screen box beyond the first monitor's
width, read against the second monitor's region and dropped as off-frame when read
against the first - needs an app whose accessibility bridge works, which this image's
does not, so it belongs to the Linux job in CI with a newer at-spi2-core. And
per-monitor scale is not expressible on X11 at all: RandR carries no per-monitor scale,
so every X11 display reports 1.0, and the scale a desktop applies is a Wayland and
compositor concept that reaches the client through the portal stream. A two-monitor X11
harness cannot test scale, and a scale parameter added to one would prove nothing.

Captions: burning a supplied .srt needs an ffmpeg built with libass. The product
asks before it burns - a build that does not list the `subtitles` filter is refused
at once, and a build that lists it is confirmed by applying the filter to one frame,
because a missing libass library advertises the filter and then fails. On a build
without it the person gets a sentence naming libass rather than ffmpeg's "No such
filter".

Where each part is exercised: the burn is tested on Windows and on Linux, where the
binary is ours or comes from a distribution that builds it with libass. The refusal
is what the macOS job exercises, because the runner's ffmpeg has no libass -
`brew install ffmpeg` pours 9.1_1 with eleven dependencies and libass is not among
them - and that is a real machine with a real limitation, not a broken one. We do
not vendor a static ffmpeg into CI to make that test burn: it would buy a badge
rather than a proof, on a platform we do not ship.

Wayland: XTest extends an X server, and a Wayland session has none to extend, so
input is refused in words there. XWayland reports one monitor for the whole
output, so the display list is coarse under Wayland and the capture is the
compositor's, not a monitor's.

Windows is what a release ships, and what is shipped is **v0.1.9**: the tag `v0.1.9`, published
19 December 2026, carrying `Drishti-0.1.9-setup.exe` (93,707,517 bytes) and its `.sha256`
beside it. That digest is
`521a73f9a541f4950ac845b7e86f17ac4c0aaf38818d4f9500bb93e10719f199`, the release publishes it,
and the downloaded file hashes to it. **Nothing newer is published**: no tag and no release
carries a later number. The tree is **0.2.0**, which is `__version__` in
`src/drishti/__init__.py`, and 0.2.0 is unpublished work rather than a version anyone can
download. The Linux column is code that runs, is packaged and is installed in a throwaway
home, but no release carries a Linux build yet. The Linux column is what the tests in
`tests/test_act_linux.py`, `tests/test_actor_linux.py`, `tests/test_capture_linux.py`,
`tests/test_atspi_linux.py` and `tests/test_client_captures_the_screen_linux.py` prove
under Xvfb with a session bus, plus
`drishti make` from the installed wheel. Read-back needs `gdbus` and an
accessibility bus; without either it returns nothing and the acknowledgement says
so instead of claiming the text landed. A password field is never read. Pasting
text the layout cannot press takes the CLIPBOARD selection for the length of one
paste and gives it back to whoever held it before, so the person's clipboard
survives it.

Linux ships as a tarball with its own installer: `packaging/linux/install.sh` puts a
private environment in `~/.local/share/drishti`, launchers in `~/.local/bin`, and a
desktop entry and icon in `~/.local/share`, with no root and nothing outside XDG
paths. `scripts/ci/linux_package.py` builds it and
`scripts/ci/linux_artifact_check.py` installs it into a throwaway home and drives a
real application with it. The `linux-artifact` job that would run both on every push is
written and not landed: `.github/workflows/ci.yml` has no such job on main, because a
workflow file needs a scope this token does not carry. Until it lands, the tarball is built
and checked by hand. The staged package that was proved that way has no tag and no published
digest, so 0.2.0 there names the tree it was built from rather than a version anyone can
download. `docs/LINUX.md` is the install page and names what is not there
yet: the voice loop is not wired into the client on Linux, and input is refused on
Wayland.

The macOS column is code a runner executes in the parts that need no grant - the `macos`
job in `ci` - and code no runner has executed in the parts that need accessibility or input
grants, which are given in System Settings. It is written that way on purpose.
