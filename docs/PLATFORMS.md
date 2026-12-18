# What works on which platform

Drishti ships on Windows today. Linux is in this tree and is proven by tests that
run on a real X server. macOS has code and has never run: no runner has executed
the suite on it, so nothing about macOS below is a claim that it works.

The point of this page is that a build should not look complete and quietly do
less. Where something is missing, it is missing in the product too: the client
offers only the modes it can carry out, and a step that cannot run refuses with a
sentence instead of doing nothing.

| | Windows | Linux | macOS |
|---|---|---|---|
| List displays, cursor position | yes | yes, XRandR | code (Quartz), never run |
| Capture the screen | yes | yes, mss; proven under Xvfb | code (ScreenCaptureKit, mss), never run |
| Move the pointer, click, wheel | yes, SendInput | yes, XTest; a click fires a real control's own callback in a test | **no backend** |
| Press named keys | yes | yes, XTest | **no backend** |
| Type ASCII text | yes | yes, XTest | **no backend** |
| Type text that is not on the layout (Telugu, emoji) | yes, Unicode key events | **no**: a non-ASCII keysym types nothing on Tk or GTK here, so this needs the clipboard path, which is not written | **no** |
| Read elements (accessibility tree) | yes, UI Automation | **no**: AT-SPI is not written | code (AX), never run |
| Press a named element | yes | **no**: it needs the tree above | code (AX), never run |
| Read a text field back after typing | yes, UI Automation | **no**: the ack reports characters posted and claims nothing about where they landed | code (AX), never run |
| Floating indicator (the pill) | yes | no: the pill window is Win32 | no |
| Global hotkey | yes, low-level keyboard hook | no: the hook is Win32 | no |
| The driving border | yes | yes, a Tk window on X11 | untested |
| Generate files (pptx, docx, xlsx, png, video) | yes | yes; a 36 KB .docx from the installed wheel is checked in CI | untested |
| Voice in, speech out | yes | yes, portable (sounddevice, the same providers) | untested |
| Phone tunnel | yes | yes, portable | untested |

Wayland: XTest extends an X server, and a Wayland session has none to extend, so
input is refused in words there. XWayland reports one monitor for the whole
output, so the display list is coarse under Wayland and the capture is the
compositor's, not a monitor's.

The Windows column is what ships. The Linux column is what the tests in
`tests/test_act_linux.py`, `tests/test_actor_linux.py` and
`tests/test_capture_linux.py` prove under Xvfb, plus `drishti make` from the
installed wheel. The macOS column is code that has never been executed by a
runner, and it is written that way on purpose.
