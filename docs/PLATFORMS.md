# What works on which platform

Drishti ships on Windows today. Linux and macOS are in this tree, in Python, and are
proven as far as the machine running them allows. Linux is proven end to end: a real
X server, a real accessibility bus, a click that fires a real control's callback, and a
typed line read back out of the application. macOS is proven in its decisions and its
bindings everywhere, and its tree read and input only where a person has granted them
- those are TCC grants a headless runner cannot give, so this page names them instead
of claiming them.

The point of this page is that a build should not look complete and quietly do
less. Where something is missing, it is missing in the product too: the client
offers only the modes it can carry out, and a step that cannot run refuses with a
sentence instead of doing nothing.

| | Windows | Linux | macOS |
|---|---|---|---|
| List displays, cursor position | yes | yes, XRandR | yes, Quartz; proved on a runner |
| Capture the screen | yes | yes, mss; proven under Xvfb | code (ScreenCaptureKit, mss); the grab needs the Screen Recording grant, and the check says whether it has it |
| Move the pointer, click, wheel | yes, SendInput | yes, XTest; a click fires a real control's own callback in a test | yes, CGEvent; refused in words without the Accessibility grant, because macOS drops a posted event silently |
| Press named keys | yes | yes, XTest | yes, CGEvent with the macOS keycode `engine/keys.py` already holds |
| Type ASCII text | yes | yes, XTest | yes, CGEvent |
| Type text that is not on the layout (Telugu, emoji) | yes, Unicode key events | yes, by pasting it: a non-ASCII keysym types nothing on this server, so the text goes on the clipboard, the paste key is sent, and the clipboard is handed back afterwards | yes, by `CGEventKeyboardSetUnicodeString` in 20-unit chunks; no remapping and no clipboard |
| Read elements (accessibility tree) | yes, UI Automation | yes: the AT-SPI tree becomes the same numbered vocabulary - role, name, box and actions - proved on a real GTK window with a button named Save and its box | yes: the AX tree becomes the same vocabulary; the walk is proved against a fake AX layer on every runner, and the real tree needs the Accessibility grant |
| Press a named element | yes | yes: the element's own box is clicked by the name a person says (`client/byname.py` resolves it), proved in `tests/test_named_control_linux.py`. The client's `--click-name` flag itself is Windows-only | yes, through `AXPress` - the control's own action, which reaches a control another window covers - rather than a coordinate click |
| Read a text field back after typing | yes, UI Automation | yes, AT-SPI through `gdbus`; text typed into a real GTK entry is read back in a test | yes, the focused element's `AXValue`; a secure field is never read |
| Floating indicator (the pill) | yes | yes, a depth-32 override-redirect X window the pill's own BGRA buffer is blitted into; proved by reading the pixel back out of the window. Not yet wired to the client's talk loop | no |
| Global hotkey | yes, low-level keyboard hook | yes, a passive grab on Ctrl+Alt+Space (XGrabKey); the grab delivers the chord to us and to nobody else, so those keys do not reach the focused window while it is held. Not yet wired into the client's talk loop | no |
| The client drives (open, type, press, click) | yes, `actor.py` | yes, `actor_linux.py`; proved on a real X11 window | yes, `actor_mac.py`: `open -a`, CGEvent, and AX for the window it raises. **Not executed on a Mac** - see below |
| The driving border | yes | yes, a Tk window on X11 | untested |
| Generate files (pptx, docx, xlsx, png, video) | yes | yes; a 36 KB .docx from the installed wheel is checked in CI | untested |
| Voice in, speech out | yes | yes, portable (sounddevice, the same providers) | untested |
| Phone tunnel | yes | yes, portable | untested |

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

The Windows column is what ships. The Linux column is what the tests in
`tests/test_act_linux.py`, `tests/test_actor_linux.py`, `tests/test_capture_linux.py`,
`tests/test_elements_linux.py`, `tests/test_atspi_linux.py` and
`tests/test_named_control_linux.py` prove under Xvfb with a session bus, plus
`drishti make` from the installed wheel. Read-back needs `gdbus` and an
accessibility bus; without either it returns nothing and the acknowledgement says
so instead of claiming the text landed. A password field is never read. Pasting
text the layout cannot press takes the CLIPBOARD selection for the length of one
paste and gives it back to whoever held it before, so the person's clipboard
survives it.

The chain on Linux is one test from end to end: the tree is read over AT-SPI, the name
"Save" is resolved to an element by `client/byname.py` - the resolver the packaged
client clicks with - the pointer goes to that element's box, XTest presses it, and the
button's own GTK callback writes a marker file. That file can only exist if the press
reached the control that was named. A second test finds the entry the same way, clicks
it, types a line and reads the line back out of the application's accessibility tree.

macOS is proved in two halves, and they are worth keeping apart. The decisions - which
AX attribute becomes which field, which roles become the vocabulary's roles, what a
secure field does, which event type a click is, how text is split into 20-unit chunks -
are proved on every runner by `tests/test_ax_mac.py` and `tests/test_act_macos.py`
against a fake AX layer and a fake Quartz. The bindings and the machine are proved by
`scripts/ci/macos_desktop_check.py` on a real macOS runner: the frameworks load, Quartz
enumerates the displays, the real pyobjc calls our backend makes are accepted, and the
product refuses in words where it cannot act.

What a macOS runner cannot prove, and this page will not pretend it does: reading the
real tree, pressing a control, typing into an application, and the client driving. All
four need the Accessibility grant, which is a person switching an app on in System
Settings > Privacy & Security; a headless runner has nobody to click it. Without the
grant macOS accepts a posted CGEvent and silently drops it, which is why `act/macos.py`
refuses before posting rather than reporting a click that never happened, and why
`client/dispatch.py` hands a Mac client no actor at all until the grant is there. The
check prints those as `COULD NOT PROVE` and names the pane. Running the same script on
a Mac with the grants, with TextEdit as the application, is what turns that column into
a proof, and it is the one step left.

The client drives on macOS through `actor_mac.py`; it has not been executed on a Mac,
and the runner cannot execute it because the Accessibility grant needs a person. What is
proved on every runner is that its verbs are the base class's own code rather than a
second copy, and that its decisions - which window a name resolves to, what `open`'s
refusal says, which keycode a pressed key becomes, what the read-back is - are the
right ones, against a fake Quartz and a fake AX layer. A Mac client without the grant
is not a broken client: `desktop_actor` hands it nothing, it runs dry-run, and the
refusal sentence names the pane.
