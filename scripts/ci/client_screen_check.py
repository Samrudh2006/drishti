"""The packaged client, on a real Windows desktop, typing and clicking.

Three things are checked, and none of them is a unit test:

1. The exe opens Notepad, types a known string, and the string is in the live UI
   tree afterwards - read back through the element reader, not from our own log.
2. A click the brain writes in FRAME coordinates is POSTED to the app the session
   names, and the pointer does not move while it happens. Background mode's whole
   claim is that the person keeps their pointer, so the assertion is the opposite of
   the one this check used to make: the pointer must still be exactly where it was
   before the run, the client's own log must say the line was posted rather than
   sent, and the typed line must be in Notepad's own edit control afterwards, read
   back from the live window. That last one is the one that carries the weight: a
   client that posted nothing at all also leaves the pointer where it was, and the
   log note is the client describing its own answer, so neither of them can tell
   "posted the click" from "posted nothing". The window can. The frame-to-screen
   arithmetic is still printed, and it is proven by the unit suite
   (`tests/test_coordinates_windows.py`, `tests/test_aim*.py`) and by
   `tests/test_background_windows.py`, which posts a click into a window that is not
   in front and reads the app's own count back.
3. A click the plan writes in FRAME coordinates lands on the control the frame showed.
   The first run cannot prove that on its own - the typed line and the click are
   separate lines - so a second run clicks a button that keeps its own count, and the
   count is what is believed. That button lives in a WinForms exe compiled by this
   check, so the window it is clicked in has an image name of its own: hosted by
   `powershell.exe` it was a terminal window, and the product refuses terminals by
   design. A third run is the control - the same probe, a target the guard refuses -
   which passes only when the check reports a refusal as a refusal.
4. The element reader returns a NON-EMPTY table. That number is the only thing
   that can prove the model is offered names at all: a table that reads empty
   means the prompt has no elements in it, whatever the code says.

    python scripts/ci/client_screen_check.py --exe dist/drishti-client.exe

Exit code 0 only when all of them pass; each prints PASS or FAIL with what it saw.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT / "src"))

import windows_engine_session as wes  # noqa: E402

TYPED = "drishti click check"
FRAME_CENTRE = (640, 360)
MAX_EDGE = 1280
# The reader says "wrote 26 elements to <file>" when it dumps, and "# 26 elements"
# when it prints the vocabulary. Matching only the second read a successful dump as
# zero, and the check reported an empty table for a tree it had just written.
COUNT = re.compile(r"(?:#\s*|wrote\s+)(\d+)\s+elements")


def desktop_size() -> tuple[int, int]:
    user32 = ctypes.windll.user32
    return int(user32.GetSystemMetrics(0)), int(user32.GetSystemMetrics(1))


def cursor() -> tuple[int, int]:
    class POINT(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

    point = POINT()
    ctypes.windll.user32.GetCursorPos(ctypes.byref(point))
    return int(point.x), int(point.y)


def move_cursor(x: int, y: int) -> None:
    ctypes.windll.user32.SetCursorPos(int(x), int(y))


def frame_size(width: int, height: int) -> tuple[int, int]:
    """What the capture caps a screen of this size to."""
    longest = max(width, height)
    if longest <= MAX_EDGE:
        return width, height
    scale = MAX_EDGE / float(longest)
    return max(1, int(width * scale)), max(1, int(height * scale))


def expected_screen(frame: tuple[int, int], screen: tuple[int, int]) -> tuple[int, int]:
    x = round(FRAME_CENTRE[0] * (screen[0] / frame[0]))
    y = round(FRAME_CENTRE[1] * (screen[1] / frame[1]))
    return min(max(x, 0), screen[0] - 1), min(max(y, 0), screen[1] - 1)


def window_rect(title: str) -> tuple[int, int, int, int] | None:
    """The first visible window whose title contains `title`, and its screen rectangle.

    Used to say whether the frame point the plan clicks is inside the app the session
    is limited to. A point outside it is not a failure of the product - background mode
    refuses a point that is not over the target - so this only reports where the app was.
    """
    user32 = ctypes.windll.user32
    found: list[int] = []
    callback_type = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def visit(hwnd: int, _param: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buffer, length + 1)
        if title.lower() in buffer.value.lower():
            found.append(int(hwnd))
        return True

    user32.EnumWindows(callback_type(visit), 0)
    if not found:
        return None

    class RECT(ctypes.Structure):
        _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

    rect = RECT()
    user32.GetWindowRect(found[0], ctypes.byref(rect))
    return int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)


def window_text(title: str) -> str | None:
    """What the edit control of the first window titled `title` holds, read from Windows.

    The same three classes the actor reads back through (`Edit`, `RichEditD2DPT`,
    `RichEdit20W`), because Notepad on Windows 11 is the third of them and the older
    class name finds nothing there. None means the window or its edit could not be
    read at all, which is not the same answer as an empty control.
    """
    user32 = ctypes.windll.user32
    found: list[int] = []
    callback_type = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def visit(hwnd: int, _param: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buffer, length + 1)
        if title.lower() in buffer.value.lower():
            found.append(int(hwnd))
        return True

    user32.EnumWindows(callback_type(visit), 0)
    if not found:
        return None
    WM_GETTEXT = 0x000D
    for klass in ("Edit", "RichEditD2DPT", "RichEdit20W"):
        control = user32.FindWindowExW(found[0], None, klass, None)
        if control:
            text = ctypes.create_unicode_buffer(4096)
            user32.SendMessageW(control, WM_GETTEXT, 4096, text)
            return str(text.value)
    return None


def grab(path: Path) -> Path | None:
    """The desktop as it is, or None when there is nothing to capture.

    A picture of the real screen is the only honest evidence of what the client
    draws: anything rendered from our own draw code is a drawing of the product,
    not the product.
    """
    try:
        from PIL import ImageGrab

        ImageGrab.grab().save(path)
    except Exception as exc:
        print(f"could not capture the desktop: {type(exc).__name__}: {exc}", flush=True)
        return None
    print(f"screenshot {path.name} {path.stat().st_size} bytes", flush=True)
    return path


def run_exe(
    exe: str,
    address: str,
    folder: Path,
    seconds: float = 120.0,
    shot_after: float = 8.0,
    target: str = "Notepad",
    # One instruction, one task. A sentence with several verbs is split into a task per
    # verb, and the scripted planner replays its plan from the first line for every task -
    # the harness says so itself in scripts/ci/windows_engine_session.py, where the same
    # mistake put "hellohello" in a box. On 20 December it put two copies of the check
    # line in Notepad ("read back 2") and the duplicate looked like a product bug in the
    # retype for a whole night.
    utterance: str = "type the check line into Notepad",
) -> tuple[int | None, Path | None]:
    """Run the packaged client to its own end; return its exit code or None.

    Its stdout and stderr go to files rather than pipes, because the window it
    opens (Notepad) inherits those handles: a pipe the child holds never reaches
    EOF, so reading it would hang a run that had already finished.
    """
    out_path, err_path = folder / "client.out", folder / "client.err"
    with out_path.open("wb") as out_f, err_path.open("wb") as err_f:
        client = subprocess.Popen(
            # Background with a declared app, not drive: the brain hands a scripted
            # model input only in background mode for one named app, and this check
            # drives a scripted brain. Drive refused every line, so the client exited
            # 0 having done nothing, which is why the element count was 0.
            [str(ROOT / exe), "--url", address, "--mode", "background", "--target-app", target,
             "--utterance", utterance,
             "--seconds", "25", "--unattended", "--log", str(folder / "client.log")],
            cwd=str(ROOT), stdout=out_f, stderr=err_f,
            env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
        )
        shot: Path | None = None
        try:
            # The window is on screen while the session runs, so the picture is
            # taken then, not after the client has closed it.
            until = time.monotonic() + shot_after
            while time.monotonic() < until and client.poll() is None:
                time.sleep(0.2)
            shot = grab(folder / "client-window.png")
            return client.wait(timeout=seconds), shot
        except subprocess.TimeoutExpired:
            client.kill()
            client.wait(timeout=20)
            return None, shot


# A window whose button keeps its own count, for the one claim the Notepad run cannot
# make: that the click itself landed. The typed line and the click are two lines, so a
# run that posted the text and dropped the click reads the same as one that did both -
# unless the thing clicked records what happened to it, and the check reads that.
#
# C#, compiled here, and the language is the point rather than a taste. Until 20 December
# this fixture was a PowerShell script, which meant the window it opened belonged to
# `powershell.exe` - and `powershell.exe` is in the product's `_TERMINALS`, so the guard
# refused every click aimed at the probe by design:
#
#     engine: sink returned for 'click 288 213': ok=False detail='Drishti does not act in
#     terminal or shell windows'
#
# The product was right and the check was wrong, and it could never have passed. A
# compiled WinForms exe gives the session an image name no other window on the runner
# shares - `python.exe` would match the brain as well as the probe, and the session is
# limited by image name - and a real button control with the standard window procedure.
CLICK_APP_CS = r'''
using System;
using System.Drawing;
using System.IO;
using System.Windows.Forms;

static class Program
{
    static string state;
    static int count;
    static int quietCount;
    static Button button;
    static Button quiet;
    static Form form;
    static Label banner;

    [STAThread]
    static void Main(string[] args)
    {
        state = args[0];
        Application.EnableVisualStyles();

        form = new Form();
        form.Text = "drishti-click-probe";
        form.Width = 340;
        form.Height = 180;
        form.StartPosition = FormStartPosition.Manual;
        form.Left = 120;
        form.Top = 120;
        form.TopMost = true;

        button = new Button();
        button.Text = "Press me";
        button.Width = 240;
        button.Height = 64;
        button.Left = 40;
        button.Top = 30;
        // The witness. The count is written by the button's own Click callback, inside
        // the window's own message loop: nothing the check does can produce it, so a
        // count of one is the window saying it was pressed and not us saying we pressed.
        button.Click += delegate
        {
            count++;
            button.Text = "pressed " + count;
            // THE WITNESS MUST BE A CHANGE THE CHANGE CHECK CAN SEE. The loop refuses a
            // `done` when nothing moved by at least its own `replan_min_area`, 0.4% of the
            // frame - 4096 px of a 1280x800 one. A button's label swapping "Press me" for
            // "pressed 1" moves the glyph pixels of one small control, which is under that,
            // so a CORRECT single press read as "the screen has not changed", the done was
            // refused, and the scripted planner replayed its plan from line 1 and pressed
            // again. Measured on 20 December: 3 presses for 3 click lines, and the verdict
            // `replayed` blamed the loop for a fixture whose press was invisible to it.
            // The whole window flipping colour is 61200 px, 6% of the frame, so the press
            // is visible to the same measurement the product uses.
            form.BackColor = (count % 2 == 1) ? Color.Lime : Color.White;
            banner.Text = "PRESSED " + count;
            try { File.WriteAllText(state + ".count", count.ToString()); }
            catch (IOException) { }
        };
        button.MouseDown += delegate
        {
            try { File.AppendAllText(state + ".events", "down " + DateTime.Now.ToString("HH:mm:ss.fff") + "\r\n"); }
            catch (IOException) { }
        };
        button.MouseUp += delegate
        {
            try { File.AppendAllText(state + ".events", "up " + DateTime.Now.ToString("HH:mm:ss.fff") + "\r\n"); }
            catch (IOException) { }
        };
        form.Controls.Add(button);

        // A control that counts and changes nothing on the screen. The button above is
        // deliberately visible, so pressing it is progress and a repeat is a person
        // pressing a stepper. This one writes its count and leaves every pixel where it
        // was, which is the only shape that can tell a repeat rule from a change - and
        // it is the shape the complaint was: a press that changed nothing, pressed again.
        quiet = new Button();
        quiet.Text = "Press me quietly";
        quiet.Width = 240;
        quiet.Height = 40;
        quiet.Left = 40;
        quiet.Top = 104;
        quiet.Click += delegate
        {
            quietCount++;
            try { File.WriteAllText(state + ".quiet", quietCount.ToString()); }
            catch (IOException) { }
        };
        form.Controls.Add(quiet);

        // A large label as well as the colour: a person looking at the screenshot in a
        // failed run can see the press, and the change is not one a font metric can hide.
        banner = new Label();
        banner.Text = "not pressed";
        banner.Font = new Font(FontFamily.GenericSansSerif, 18, FontStyle.Bold);
        banner.AutoSize = false;
        banner.Width = 300;
        banner.Height = 40;
        banner.Left = 20;
        banner.Top = 98;
        form.Controls.Add(banner);

        Timer timer = new Timer();
        timer.Interval = 100;
        timer.Tick += delegate
        {
            try
            {
                Point corner = button.PointToScreen(new Point(0, 0));
                File.WriteAllText(state + ".rect",
                    corner.X + " " + corner.Y + " " + button.Width + " " + button.Height);
                // The button's own handle: the check compares it with the window that is
                // actually at the point, so "the press never reached it" becomes "the point
                // is not on the button" or "the point is on the button and it did not act".
                File.WriteAllText(state + ".handle", button.Handle.ToInt64().ToString());
            }
            catch (IOException) { }
        };
        timer.Start();

        Application.Run(form);
    }
}
'''

# The image name the session is told to act in. Its own name, and the guard's own
# function is asked about it before a run is spent: a name the guard refuses would put
# this check back where it was on 20 December.
PROBE_IMAGE = "drishti-click-probe.exe"
# A target the guard refuses by design, for the control below, and the process that hosts
# the control's window. Both are the same name on purpose: the guard refuses a click in a
# window of the named app, so a control that names a terminal has to have a terminal's
# window to click at, or the client refuses earlier - for a window that is not there -
# and never reaches the sink whose refusal the control exists to read.
REFUSED_TARGET = "powershell.exe"

# The control's window, hosted by the terminal itself. This is the fixture the real probe
# used to be, kept for the one thing it is good for: a window the guard protects, with a
# button that counts its own presses, so "the product declined" can be told from "the click
# went nowhere". It is PowerShell and that is the point of it.
REFUSAL_APP = r'''
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing

$state = $args[0]
$script:count = 0

$form = New-Object System.Windows.Forms.Form
$form.Text = "drishti-refusal-probe"
$form.Width = 340
$form.Height = 180
$form.StartPosition = "Manual"
$form.Left = 120
$form.Top = 120
$form.TopMost = $true

$button = New-Object System.Windows.Forms.Button
$button.Text = "Press me"
$button.Width = 240
$button.Height = 64
$button.Left = 40
$button.Top = 30
$button.Add_Click({
    $script:count += 1
    $button.Text = "pressed $script:count"
    Set-Content -Path "$state.count" -Value $script:count
})
$form.Controls.Add($button)

$timer = New-Object System.Windows.Forms.Timer
$timer.Interval = 100
$timer.Add_Tick({
    $corner = $button.PointToScreen([System.Drawing.Point]::new(0, 0))
    Set-Content -Path "$state.rect" -Value "$($corner.X) $($corner.Y) $($button.Width) $($button.Height)"
    Set-Content -Path "$state.handle" -Value $button.Handle
})
$timer.Start()

[System.Windows.Forms.Application]::Run($form)
'''


def _refusal_window_argv(script: Path, state: Path) -> list[str]:
    """The control's window is hosted by the app the guard refuses, by construction.

    Named as a function so the one thing that made the first control useless - a target
    the guard refuses and a window that belongs to something else - can be asserted
    without a Windows machine.
    """
    return [
        REFUSED_TARGET, "-NoProfile", "-WindowStyle", "Hidden", "-ExecutionPolicy", "Bypass",
        "-File", str(script), str(state),
    ]
# The product's own sentence for a refused click, out of the client log: the sink answers
# the line and the loop ends on that detail. Both lines carry it, so one match is enough.
REFUSAL = re.compile(r"detail='(Drishti does not act[^']*)'")


def product_refusal(log_text: str) -> str | None:
    """The sentence the product used to refuse a click, when it refused one."""
    match = REFUSAL.search(log_text)
    return match.group(1) if match else None


def click_verdict(pressed: int, refusal: str | None, sent: int = 1) -> tuple[str, str]:
    """What a click run's two facts mean, in one place so they cannot be confused.

    Three verdicts, because they are three different faults:

    * ``landed`` - one click line, one press, recorded by the button's own callback.
    * ``refused`` - the product declined by design and said so. For a probe hosted in a
      window the guard protects that is the correct product behaviour and a failed probe;
      it is never a click that landed nowhere.
    * ``dropped`` - the product said nothing, and the control recorded nothing. This is
      the fault the check exists to find.
    * ``replayed`` - the press landed, and the plan ran the click more than once. On 20
      December one click line pressed the button twice because the scripted planner replays
      its plan from the first line for every task, and the done gate refused a `done` for a
      screen that had not changed. A pass that counts two presses as success would call a
      double action in somebody's app a good run.
    * ``doubled`` - one click line, more than one press: the client pressed twice for one
      line, which no replay can explain.

    Kept as a function rather than three branches in the middle of the run so the
    distinction can be proved on a machine with no Windows at all: a check that reports a
    refusal and a dropped click with the same words cannot tell a working guard from a
    broken sink, and that is exactly how a night went.
    """
    if pressed > 1 and sent > 1:
        return "replayed", (
            f"the click landed {pressed} times for {sent} click lines: the plan ran it more than once, "
            "so the press works and the loop is repeating it"
        )
    if pressed > 1:
        return "doubled", f"one click line pressed the button {pressed} times"
    if pressed == 1:
        return "landed", "the clicked button counted its own press (1 press recorded by the window)"
    if refusal:
        return "refused", (
            f"the product refused to act in that window ({refusal}), and the probe recorded {pressed} presses"
        )
    return "dropped", (
        f"the clicked button counted {pressed} presses and the product never said it refused"
    )


def _csc() -> Path:
    """The C# compiler that ships with the .NET Framework on a Windows runner."""
    windir = Path(os.environ.get("WINDIR", r"C:\Windows"))
    tried: list[Path] = []
    for rel in ("Microsoft.NET/Framework64/v4.0.30319", "Microsoft.NET/Framework/v4.0.30319"):
        candidate = windir / rel / "csc.exe"
        tried.append(candidate)
        if candidate.exists():
            return candidate
    raise FileNotFoundError("no csc.exe at " + ", ".join(str(p) for p in tried))


def click_plan(fx: int, fy: int) -> str:
    """The scripted planner's lines for the click run, one reply per turn.

    The plan used to be ONE reply holding both lines: `click fx fy` and `done`. The fake
    provider repeats its last reply when a task asks again, and a task DOES ask again -
    legitimately - when the screen did not change, because the product's rule is to say
    what it measured and let the model choose another route (tests/test_nothing_changed_
    sentence.py:128, a second route that works finishes the task). So every one of those
    turns was answered with the whole reply from line 1, and line 1 is the click. The
    press landed three times and the verdict blamed the loop.

    The product was right at every step. The harness was wrong twice: it made the press
    too small for the change check to see (184726cf), and then it answered a legitimate
    new turn with the plan again. Written as two replies, the planner RESUMES: turn one
    gets the click, turn two gets the done, and a turn after that repeats the done rather
    than pressing again. That is the whole fix, and it is in the fixture because the
    fixture is what replays.
    """
    return f'click {fx} {fy}\n---\ndone "clicked the counter"\n'


def build_click_probe(folder: Path) -> Path:
    """Compile the click probe into an exe with an image name of its own."""
    source = folder / "click-probe.cs"
    source.write_text(CLICK_APP_CS, encoding="utf-8")
    out = folder / PROBE_IMAGE
    csc = _csc()
    argv = [
        str(csc), "/nologo", "/target:winexe", f"/out:{out}",
        f"/r:{csc.parent / 'System.Windows.Forms.dll'}",
        f"/r:{csc.parent / 'System.Drawing.dll'}",
        f"/r:{csc.parent / 'System.dll'}",
        str(source),
    ]
    done = subprocess.run(argv, capture_output=True, text=True, timeout=180)  # noqa: S603 - fixed argv, no shell
    if done.returncode != 0 or not out.exists():
        raise RuntimeError(f"csc exited {done.returncode}: {(done.stdout + done.stderr).strip()[:800]}")
    return out


def window_at_point(x: int, y: int) -> tuple[int, str, int]:
    """The window at a screen point, its class, and its process.

    This is the measurement the click needed all along: with the point right and the
    control recording nothing, either the window at that point is not the control, or it
    is and the messages still do not reach it. The class name tells the two apart - a
    WinForms button's class starts with `WindowsForms10.BUTTON`, its form's does not.
    """
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    point = wintypes.POINT(int(x), int(y))
    handle = int(user32.WindowFromPoint(point) or 0)
    name = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(handle, name, len(name))
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(handle, ctypes.byref(pid))
    return handle, name.value, int(pid.value)


def click_effect(folder: Path, exe: str, port: int, screen: tuple[int, int], frame: tuple[int, int]) -> list[str]:
    """Click a button that counts its own presses, and believe only the count.

    The first run proves that input reached the app; it cannot prove that the click
    landed, because the typed line and the click are separate lines and the window
    holds no record of the click. This run gives the click something to change: a
    WinForms button that increments a counter and writes it to a file. The check
    computes the button's screen rectangle from the window itself, converts it into
    frame coordinates the way the capture does, and the plan clicks exactly that
    point. Afterwards the counter is read from the file - the app's own record, not
    the client's answer about itself.

    Two runs, and the second is about this check rather than the product. The probe is
    hosted in an image the guard allows; the control points the same probe at
    `powershell.exe`, which the guard refuses by name, and requires the check to report
    that as a refusal rather than as a click that landed nowhere. A check that has never
    been seen to fail is a claim, and a check that cannot tell its own two failures apart
    is a claim as well.

    What this does not prove: that a client which dropped the click says so in its
    answer. The count says the click did not land; it cannot say which sentence of the
    answer was wrong. It does prove the end-to-end claim the product makes - a click
    planned in frame coordinates reaches the control the frame showed, with the pointer
    still wherever the person left it.
    """
    problems: list[str] = []
    from drishti.engine.protected import app_refusal

    allowed = app_refusal(PROBE_IMAGE)
    print(
        ("PASS" if not allowed else "FAIL")
        + f": the guard allows the probe's own image name ({PROBE_IMAGE!r})"
        + ("" if not allowed else f" - it refuses it: {allowed}"),
        flush=True,
    )
    if allowed:
        return [f"the guard refuses the click probe's own image name: {allowed}"]
    try:
        probe_exe = build_click_probe(folder)
    except (OSError, RuntimeError) as exc:
        print(f"FAIL: the click probe could not be built ({exc})", flush=True)
        return [f"the click probe could not be built: {exc}"]
    print(f"click probe built: {probe_exe}", flush=True)
    problems.extend(_click_run(folder, exe, port, screen, frame, probe_exe))
    problems.extend(_refusal_control(folder, exe, port + 2, screen, frame))
    return problems


def _start_probe(probe_exe: Path, state: Path) -> subprocess.Popen[bytes]:
    """Start the fixture on a fresh state prefix, with no stale answers under it."""
    for stale in (
        state.with_suffix(".rect"),
        state.with_suffix(".count"),
        state.with_suffix(".events"),
        state.with_suffix(".handle"),
    ):
        stale.unlink(missing_ok=True)
    return subprocess.Popen([str(probe_exe), str(state)], cwd=str(probe_exe.parent))  # noqa: S603 - fixed argv


def _probe_rect(state: Path, timeout: float = 20.0) -> tuple[int, int, int, int] | None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        time.sleep(0.2)
        path = state.with_suffix(".rect")
        if path.exists():
            values = path.read_text(encoding="utf-8").split()
            if len(values) == 4:
                try:
                    return (int(values[0]), int(values[1]), int(values[2]), int(values[3]))
                except ValueError:
                    continue
    return None


def _quiet_count(state: Path) -> int:
    """How many times the probe's quiet button was pressed, from the window's own file."""
    path = state.with_suffix(".quiet")
    if not path.exists():
        return 0
    try:
        return int(str(path.read_text(encoding="utf-8")).strip() or "0")
    except ValueError:
        return 0


def _probe_count(state: Path) -> int:
    """The count the button wrote itself. Absent means nothing pressed it."""
    path = state.with_suffix(".count")
    if not path.exists():
        return 0
    try:
        return int(path.read_text(encoding="utf-8").strip() or "0")
    except ValueError:
        return 0


def _click_run(
    folder: Path, exe: str, port: int, screen: tuple[int, int], frame: tuple[int, int], probe_exe: Path
) -> list[str]:
    """The real assertion: a click planned in frame coordinates lands on the button."""
    problems: list[str] = []
    state = folder / "click-probe"
    app = _start_probe(probe_exe, state)
    brain = None
    try:
        rect = _probe_rect(state)
        if rect is None:
            print("FAIL: the click probe never wrote its button's rectangle", flush=True)
            return ["the click probe never opened a window, so the click was not checked"]
        left, top, width, height = rect
        cx, cy = left + width // 2, top + height // 2
        # Screen pixels back into the frame the plan is written in: the inverse of the
        # conversion the first run checks, and the reason the point is exact.
        fx = round(cx * frame[0] / screen[0])
        fy = round(cy * frame[1] / screen[1])
        # The probe clicks a coordinate on purpose: this is the geometry case, and the
        # by-name press is measured by `scripts/ci/client_click_by_name_check.py`, which
        # the same workflow runs three ways. A coordinate aimed at a control the table
        # names is refused by the sink, so this probe will refuse too until it has a
        # target the table cannot name - a drawn region rather than a button. That is the
        # next change here, not a reason to weaken the sink.
        plan = folder / "plan-click.txt"
        plan.write_text(click_plan(fx, fy), encoding="utf-8")
        print(f"click probe button at screen ({cx},{cy}) is frame ({fx},{fy})", flush=True)
        # What is actually at that point, and what the probe says its button is. The
        # point being right is not the same fact as the point being on the control.
        handle, klass, pid = window_at_point(cx, cy)
        button = 0
        handle_path = state.with_suffix(".handle")
        if handle_path.exists():
            try:
                button = int(str(handle_path.read_text(encoding="utf-8")).strip() or "0")
            except ValueError:
                button = 0
        print(
            f"the window at ({cx},{cy}) is hwnd={handle:#x} class={klass!r} pid={pid}; "
            f"the probe's button is hwnd={button:#x}",
            flush=True,
        )
        if handle and button and handle != button:
            print("the point is not over the button, so no press can reach it from there", flush=True)
            problems.append(
                f"the point ({cx},{cy}) is over hwnd={handle:#x} ({klass}), not the probe's button "
                f"hwnd={button:#x}"
            )

        brain, handle = wes.start_brain(port, folder / "brain-click.log", plan, provider=wes.PROVIDER)
        try:
            host = wes.wait_for_port(port, brain)
            if host is None:
                print(tail(folder / "brain-click.log", 2000), flush=True)
                return ["the brain for the click run never answered"]
            address = f"ws://{host}:{port}/v1/session"
            before = cursor()
            run_folder = folder / "click-run"
            run_folder.mkdir(exist_ok=True)
            code, _shot = run_exe(
                exe,
                address,
                run_folder,
                target=PROBE_IMAGE,
                utterance="click the button that counts its presses",
            )
            print(f"click run: client exited with {code}", flush=True)
            deadline = time.monotonic() + 5.0
            pressed = _probe_count(state)
            while time.monotonic() < deadline and pressed < 1:
                time.sleep(0.1)
                pressed = _probe_count(state)
            log_path = run_folder / "client.log"
            log_text = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
            refusal = product_refusal(log_text)
            # How many click lines the brain handed to the sink. One planned click is one
            # line; more than one is the scripted planner replaying its plan, which pressed
            # the button twice on 20 December and would otherwise read as a pass.
            brain_path = folder / "brain-click.log"
            brain_text = brain_path.read_text(encoding="utf-8", errors="replace") if brain_path.exists() else ""
            sent = len(re.findall(r"line handed to the sink: verb=click", brain_text))
            verdict, sentence = click_verdict(pressed, refusal, sent)
            ok = verdict == "landed"
            print(("PASS" if ok else "FAIL") + f": {sentence}", flush=True)
            # What the button itself saw. Three answers, three different faults: nothing
            # means the messages never reached this window (a wrong window or a point
            # outside it, or a toolkit that ignores posted input); a down with no up means
            # the press never completed; both with no click means the button got the
            # messages and WinForms did not read them as a press.
            events_path = state.with_suffix(".events")
            seen = [
                line.split()[0]
                for line in (events_path.read_text(encoding="utf-8", errors="replace").splitlines() if events_path.exists() else [])
                if line.strip()
            ]
            print(f"the button's own mouse events: {seen or 'none'}", flush=True)
            if verdict == "replayed":
                problems.append(
                    f"the click landed {pressed} times for {sent} click lines: one planned click ran "
                    "the press more than once"
                )
            elif verdict == "doubled":
                problems.append(f"one click line pressed the button {pressed} times")
            elif verdict == "refused":
                problems.append(
                    f"the product refused the probe's own window ({refusal}), so the probe is hosted "
                    "somewhere the guard protects and the click was never tested"
                )
            elif not ok:
                if not seen:
                    problems.append(
                        "the button received neither a mouse down nor an up, so the posted messages never reached it"
                    )
                elif "down" in seen and "up" not in seen:
                    problems.append("the button received the down and not the up, so the press never completed")
                else:
                    problems.append("the button received both messages and still raised no click")
                # Where the click went, in the window's own coordinates, and which window
                # took the messages: the two things that tell a wrong point from a wrong
                # window, and neither is visible from the count alone.
                print("--- client log (click run) ---", flush=True)
                print(tail(run_folder / "client.log", 3000), flush=True)
            still = cursor() == before
            print(
                ("PASS" if still else "FAIL")
                + f": the pointer never moved in the click run (was {before}, is {cursor()})",
                flush=True,
            )
            if not still:
                problems.append(f"the pointer moved from {before} to {cursor()} while clicking the probe")
        finally:
            brain.terminate()
            try:
                brain.wait(timeout=20)
            except subprocess.TimeoutExpired:
                brain.kill()
            handle.close()
    finally:
        app.terminate()
        try:
            app.wait(timeout=10)
        except subprocess.TimeoutExpired:
            app.kill()
    return problems


def _refusal_control(
    folder: Path, exe: str, port: int, screen: tuple[int, int], frame: tuple[int, int]
) -> list[str]:
    """Click at a window the guard refuses, and read what the product says about it.

    The condition this check has to meet, in its own words: it must be able to fail, and a
    refusal must not look like a dropped click. `powershell.exe` is in the product's
    terminal list, so the session refuses it by name; the control passes only when the
    check reports that refusal as a refusal, with the control's own count still at zero. A
    landed click here would mean the guard let input into a terminal, and a silent zero
    would mean this check cannot tell a working guard from a broken sink.

    The window has to belong to the app the guard refuses, and that is the whole lesson of
    the first version of this control. It named `powershell.exe` while the window at the
    point belonged to the compiled probe, so the client found no window of the named app,
    exited before any line reached the sink, and the check read that as a dropped click -
    the same confusion, one layer out. `_refusal_window_argv` hosts the window in the
    terminal itself, so the refusal the control reads is the guard's.
    """
    problems: list[str] = []
    state = folder / "refuse-probe"
    for stale in (state.with_suffix(".rect"), state.with_suffix(".count"), state.with_suffix(".handle")):
        stale.unlink(missing_ok=True)
    script = folder / "refusal-probe.ps1"
    script.write_text(REFUSAL_APP, encoding="utf-8")
    app = subprocess.Popen(_refusal_window_argv(script, state))  # noqa: S603 - fixed argv, no shell
    brain = None
    try:
        rect = _probe_rect(state)
        if rect is None:
            print("FAIL: the refusal control's probe never wrote its button's rectangle", flush=True)
            return ["the refusal control's probe never opened a window"]
        left, top, width, height = rect
        cx, cy = left + width // 2, top + height // 2
        fx = round(cx * frame[0] / screen[0])
        fy = round(cy * frame[1] / screen[1])
        # Which process owns the window at that point. The control is only a control if
        # the window really is the terminal's, and that is cheap to say and impossible to
        # argue with afterwards.
        handle_at_point, klass, pid = window_at_point(cx, cy)
        print(
            f"refusal control: the window at ({cx},{cy}) is hwnd={handle_at_point:#x} "
            f"class={klass!r} pid={pid}, and the target is {REFUSED_TARGET!r}",
            flush=True,
        )
        plan = folder / "plan-refuse.txt"
        plan.write_text(f'click {fx} {fy}\ndone "clicked the counter"\n', encoding="utf-8")
        run_folder = folder / "refuse-run"
        run_folder.mkdir(exist_ok=True)
        brain, handle = wes.start_brain(port, folder / "brain-refuse.log", plan, provider=wes.PROVIDER)
        try:
            host = wes.wait_for_port(port, brain)
            if host is None:
                print("FAIL: the refusal control's brain never answered", flush=True)
                return ["the brain for the refusal control never answered"]
            address = f"ws://{host}:{port}/v1/session"
            code, _shot = run_exe(
                exe,
                address,
                run_folder,
                target=REFUSED_TARGET,
                utterance="click the button that counts its presses",
            )
            pressed = _probe_count(state)
            log_path = run_folder / "client.log"
            log_text = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
            # The refusal is the BRAIN's sentence, not the client's: the guard runs where the
            # line is judged and the client only carries the answer back. Reading the client
            # log alone is why this control reported `dropped` for a refusal that had already
            # happened - on ca993b70 the brain wrote `sink returned for 'click 288 213':
            # ok=False detail='Drishti does not act in terminal or shell windows'` while the
            # client log held three startup lines and nothing else.
            brain_path = folder / "brain-refuse.log"
            brain_text = brain_path.read_text(encoding="utf-8", errors="replace") if brain_path.exists() else ""
            refusal = product_refusal(brain_text) or product_refusal(log_text)
            verdict, sentence = click_verdict(pressed, refusal)
            ok = verdict == "refused"
            print(f"refusal control: client exited with {code}", flush=True)
            print(
                ("PASS" if ok else "FAIL")
                + f": the check tells a refusal from a dropped click ({verdict}) - {sentence}",
                flush=True,
            )
            if verdict == "landed":
                problems.append(
                    f"the guard let a click into {REFUSED_TARGET}, so a protected window took input and "
                    "the refusal control proves nothing"
                )
            elif not ok:
                problems.append(
                    f"the product neither acted nor refused for {REFUSED_TARGET}, so a refusal and a "
                    "dropped click look the same in this check"
                )
            if not ok:
                # Every file that run wrote, because a client that dies without a word is
                # the case where the check must not guess. The first version printed only
                # client.log, and the run that failed had three startup lines in it and
                # nothing else - the reason was in a file the check did not read.
                for path in (log_path, run_folder / "client.out", run_folder / "client.err",
                             folder / "brain-refuse.log"):
                    print(f"--- {path.name} (refusal control) ---", flush=True)
                    print(tail(path, 3000), flush=True)
        finally:
            brain.terminate()
            try:
                brain.wait(timeout=20)
            except subprocess.TimeoutExpired:
                brain.kill()
            handle.close()
    finally:
        app.terminate()
        try:
            app.wait(timeout=10)
        except subprocess.TimeoutExpired:
            app.kill()
    return problems


# A Tk window with one entry, for the measurement below. Tk is the case that decides
# whether "no edit control, so refuse" is safe: a Tk toplevel handles WM_CHAR itself, so it
# takes the characters in its own window and nowhere else.
TK_ENTRY = r'''
import tkinter as tk

root = tk.Tk()
root.title("drishti-tk-typing")
root.geometry("420x120+200+200")
entry = tk.Entry(root, width=40)
entry.pack(pady=20)
root.lift()
root.focus_force()
entry.focus_force()
root.after(180000, root.destroy)
root.mainloop()
'''


def _window_by_title(title: str, timeout: float = 20.0) -> int:
    """The first visible window whose title contains `title`."""
    user32 = ctypes.windll.user32
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        found: list[int] = []
        callback_type = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def visit(hwnd: int, _param: int, wanted: str = title, hits: list[int] = found) -> bool:
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buffer = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buffer, length + 1)
            if wanted in buffer.value:
                hits.append(int(hwnd))
                return False
            return True

        user32.EnumWindows(callback_type(visit), 0)
        if found:
            return found[0]
        time.sleep(0.2)
    return 0


def typing_targets(folder: Path) -> list[str]:
    """Where typing would go, in a Tk window and in Notepad, printed side by side.

    The measurement that decides one rule: `keys_to` polls for the thread's focus, then
    searches the app's children for an edit class, then uses the top-level window and says
    so. Tk needs that last step - its toplevel takes `WM_CHAR` itself - and Notepad needs the
    children search, because its edit control is a child that only becomes the focus window
    once the just-opened app has taken focus. Both are printed with the window each step
    found, so "it worked" and "it found the right window" are not the same sentence.

    Reads `WinDesk`'s own private steps on purpose: this is a measurement of those steps, and
    a public wrapper that could drift from them would measure the wrapper.
    """
    problems: list[str] = []
    from ctypes import wintypes

    from drishti.act.background import Target
    from drishti.act.win_post import WinDesk

    desk = WinDesk()
    runs: list[tuple[str, subprocess.Popen[bytes], str]] = []
    tk = subprocess.Popen([sys.executable, "-c", TK_ENTRY])  # noqa: S603 - fixed argv
    runs.append(("tk", tk, "drishti-tk-typing"))
    notepad = subprocess.Popen(["notepad.exe"])  # noqa: S603 - fixed argv, the app under test
    runs.append(("notepad", notepad, "Notepad"))
    try:
        for label, _proc, title in runs:
            handle = _window_by_title(title)
            if not handle:
                print(f"FAIL: no {title} window opened, so {label} was not measured", flush=True)
                problems.append(f"the {label} window never opened")
                continue
            owner = desk.owner(handle)
            if owner is None:
                print(f"FAIL: the {label} window's owner could not be read", flush=True)
                problems.append(f"the {label} window's owner could not be read")
                continue
            target = Target(pid=owner[0], started=owner[1], name=desk.name(handle) or title)
            top = desk._top_window(target.pid)
            thread = desk._user32.GetWindowThreadProcessId(wintypes.HWND(top), None)
            focus = desk._focused_window(thread, target)
            field = desk._field_under(top, target)
            chosen, note = desk.keys_to(target)
            print(
                f"typing target {label}: top={top:#x} ({desk._class_of(top)}), "
                f"focus={focus:#x} ({desk._class_of(focus) if focus else 'none'}), "
                f"field={field:#x} ({desk._class_of(field) if field else 'none'}), "
                f"chosen={chosen:#x} ({desk._class_of(chosen) if chosen else 'none'})",
                flush=True,
            )
            print(f"typing target {label}: the answer would say {note or 'a field, no note'}", flush=True)
            if not chosen:
                problems.append(f"{label}: typing would have no window to go to")
            elif chosen == top and field:
                problems.append(f"{label}: the frame was chosen although a field was found under it")
    finally:
        for _label, proc, _title in runs:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
    return problems


def element_dump(folder: Path) -> tuple[str, int]:
    """The live UI tree as the element reader sees it, and how many it found.

    `--dump` writes the tree the brain would be handed and prints the numbered
    vocabulary the model would be given, so this is the same reader and the same
    rendering, not a second implementation of either.
    """
    tree = folder / "tree.json"
    out = subprocess.run(
        [sys.executable, "-m", "drishti", "elements", "--dump", str(tree),
         "--title", "Notepad", "--any-token", "--max-lines", "40"],
        cwd=str(ROOT), capture_output=True, text=True, timeout=90,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
    )
    text = (out.stdout or "") + (out.stderr or "")
    (folder / "elements.txt").write_text(text, encoding="utf-8")
    found = COUNT.search(text)
    count = int(found.group(1)) if found else 0
    # What the model was actually given is the tree, not the summary line: read the
    # dump back so the typed line is looked for in the elements themselves.
    if tree.is_file():
        try:
            dumped = json.loads(tree.read_text(encoding="utf-8"))
        except ValueError:
            dumped = {}
        elements = dumped.get("elements") or []
        if elements:
            count = max(count, len(elements))
            lines = [f"{e.get('role', '')} {str(e.get('name', ''))!r} value={str(e.get('value', ''))!r}" for e in elements]
            text += "\n".join(lines[:40])
            (folder / "elements.txt").write_text(text, encoding="utf-8")
    return text, count


def plan_text() -> str:
    """The scripted planner's plan, as one reply: it runs once, for the one task asked for.

    Kept as a function so a test can hold the shape that matters - the plan carries the
    typed line exactly once, and the utterance asks for one thing, so the planner's single
    reply is not replayed from its first line for a second task.
    """
    return (
        f'open "Notepad"\ntype "{TYPED}"\n'
        f'click {FRAME_CENTRE[0]} {FRAME_CENTRE[1]}\ndone "typed and clicked"\n'
    )


def tail(path: Path, limit: int = 1200) -> str:
    if not path.exists():
        return ""
    return path.read_text(encoding="utf-8", errors="replace")[-limit:]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", default="dist/drishti-client.exe")
    parser.add_argument("--port", type=int, default=8795)
    args = parser.parse_args(argv)

    folder = ROOT / "client-screen-check"
    folder.mkdir(exist_ok=True)
    plan = folder / "plan.txt"
    plan.write_text(plan_text(), encoding="utf-8")

    screen = desktop_size()
    frame = frame_size(*screen)
    want = expected_screen(frame, screen)
    print(f"desktop {screen[0]}x{screen[1]}, frame {frame[0]}x{frame[1]}, expected pointer {want}", flush=True)

    brain, handle = wes.start_brain(args.port, folder / "brain.log", plan, provider=wes.PROVIDER)
    problems: list[str] = []
    try:
        host = wes.wait_for_port(args.port, brain)
        if host is None:
            print(tail(folder / "brain.log", 2000), flush=True)
            return 1
        # wait_for_port answers with the host that accepted a connection, not a URL.
        # Handing that to --url is what every run of this check did: the client
        # refused it as an invalid URI and the check measured a program that had
        # already died.
        address = f"ws://{host}:{args.port}/v1/session"
        print(f"brain listening at {address}", flush=True)
        # Away from the expected point first, so a pointer that never moved cannot
        # look like a click that landed correctly.
        move_cursor(0, 0)
        before = cursor()
        code, shot = run_exe(args.exe, address, folder)
        print(f"client exited with {code}", flush=True)
        time.sleep(1.0)

        text, count = element_dump(folder)
        print(f"elements: the reader returned {count} for the front window", flush=True)
        # The first three element lines the model was given, then the rest of the
        # reader's output, so a count with no names behind it is visible as such.
        element_lines = [ln for ln in text.splitlines() if " value=" in ln]
        for line in element_lines[:3]:
            print(f"  {line}", flush=True)
        for line in text.strip().splitlines()[:8]:
            print(f"  {line}", flush=True)
        if count <= 0:
            problems.append("the element reader returned an empty table")

        typed = TYPED in text or TYPED.replace(" ", "") in text.replace(" ", "")
        print(("PASS" if typed else "FAIL") + f": the typed line is in the live UI tree ({TYPED!r})", flush=True)
        if not typed:
            problems.append("the typed line never reached the window")

        if shot is None:
            print("no screenshot: the client drew no window we could capture", flush=True)

        # The mode's promise, measured: the pointer is where it was before the run.
        landed = cursor()
        still = landed == before
        print(
            ("PASS" if still else "FAIL")
            + f": the pointer never moved (was {before} before the run, is {landed} after; "
            f"the frame point maps to {want})",
            flush=True,
        )
        if not still:
            problems.append(f"the pointer moved from {before} to {landed} in background mode")

        rect = window_rect("Notepad")
        inside = rect is not None and rect[0] <= want[0] <= rect[2] and rect[1] <= want[1] <= rect[3]
        print(
            f"the frame point {want} is {'inside' if inside else 'outside'} the Notepad window "
            f"{rect if rect is not None else '(no window found)'}",
            flush=True,
        )

        # The window itself, read back: the one answer a client that posted nothing
        # cannot give. This is the assertion the other two rest on.
        # Polled for a few seconds: Notepad applies the characters on its own thread,
        # and a read that lands a moment early would fail a run that worked.
        shown = window_text("Notepad")
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and not (shown is not None and TYPED in shown):
            time.sleep(0.1)
            shown = window_text("Notepad")
        # A substring check accepted the original regression: two consecutive copies
        # still contain the line. Count in the actual edit, not in the tree dump/log.
        copies = shown.count(TYPED) if shown is not None else None
        read_back = copies == 1
        print(
            ("PASS" if read_back else "FAIL")
            + f": Notepad's edit holds exactly one copy of the typed line "
            f"(read back {copies if copies is not None else 'unreadable'})",
            flush=True,
        )
        if not read_back:
            problems.append("Notepad's edit did not confirm exactly one copy of the typed line")

        # How the line reached the app is the sink's sentence, and the sink's sentence is
        # in the brain's log. This used to look for "no pointer moved" in the CLIENT's log,
        # which the client never writes: the phrase belongs to the sink, so the check went
        # red on a run that worked. Assert the property instead of one spelling of one
        # word: the sink said the line landed in the field, and it named where it posted.
        log_path = folder / "brain.log"
        log_text = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
        answer = re.search(r"sink returned for 'type[^']*': ok=(\w+) detail='([^']*)'", log_text)
        said = bool(
            answer
            and answer.group(1) == "True"
            and "field shows it" in answer.group(2)
            and re.search(r"posted to \S+", answer.group(2))
        )
        where = answer.group(2) if answer else "no answer for the type line"
        print(
            ("PASS" if said else "FAIL")
            + f": the sink reported the line landing in the field, and named where it posted ({where})",
            flush=True,
        )
        if not said:
            problems.append("the sink did not report the line landing in the field, or did not name where it posted")
        # The client's log is where the mode says how the line reached the app, which
        # window the characters were posted to and what the read-back saw. It lives in
        # this folder, which the job does not upload, so a failure prints its tail -
        # the same reason the brain's log is printed when the brain never answers.
        if not read_back or not said:
            print("--- client log ---", flush=True)
            print(tail(folder / "client.log", 3000), flush=True)
    finally:
        try:
            brain.terminate()
            brain.wait(timeout=20)
        except Exception:
            brain.kill()
        handle.close()

    # The click, on a control that records its own effect. Its own run, because the
    # session is limited to one app and the app has to be the one with the counter.
    # Where typing would go, in a Tk window and in Notepad: the two cases the rule has to
    # serve at once, measured on the runner that has both.
    try:
        problems.extend(typing_targets(folder))
    except Exception as exc:  # a measurement that cannot run is a failure, not a skip
        print(f"FAIL: the typing targets could not be measured ({type(exc).__name__}: {exc})", flush=True)
        problems.append(f"the typing targets could not be measured: {type(exc).__name__}: {exc}")

    try:
        problems.extend(click_effect(folder, args.exe, args.port + 1, screen, frame))
    except Exception as exc:  # a probe that cannot start is a failure, not a skip
        print(f"FAIL: the click probe could not run ({type(exc).__name__}: {exc})", flush=True)
        problems.append(f"the click probe could not run: {type(exc).__name__}: {exc}")

    if problems:
        for path in (folder / "client.log", folder / "client.out", folder / "client.err", folder / "brain.log",
                     folder / "click-run" / "client.log", folder / "brain-click.log"):
            print(f"--- {path.name} (tail) ---", flush=True)
            print(tail(path), flush=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
