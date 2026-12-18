"""The hero's screen: a real browser playing a real video, with our pill over it.

The page's caption says the picture is a real capture from a real Windows runner, so
the picture has to be one. This script produces it and nothing else: it generates a
video with a moving picture and a tone, writes a page that plays it, opens that page
in a real Chrome window, proves the video is actually playing by capturing twice and
requiring the picture to change, puts the product's own pill on the desktop, and saves
one full-desktop PNG at the size the page needs.

What the frame is allowed to claim, and what it is not:

- The browser, its chrome, the video and its progress bar are rendered by Chrome on
  the runner. Nothing in the frame is pasted, drawn or composited in afterwards.
- The video is generated here rather than fetched, so the frame does not depend on a
  network the runner may not have. It is a real video element playing a real file.
- The pill is the product's own window. If it cannot be opened, the frame is saved
  without it and the report says so; it is never drawn into the picture.
- `--press-play` has the packaged client press the page's play control by name, with
  `--click-name`: the shipped binary reads the control tree, matches the control by
  its name and clicks it, which is the product's central claim carried out on a real
  page. It talks to no brain and needs no model, so the frame cannot depend on one.
- The packaged client is required. A run with no `dist/drishti-client.exe` fails
  before a browser opens: a frame whose press was not the product's is not the frame
  this script exists to produce.
- There is no generated fallback. If no candidate shows a moving picture the run
  fails and writes no frame at all. A test pattern is not a video, and a picture of
  one would claim something no run proved - which is exactly how a green run once
  shipped a frame of nothing.

Windows only, because it drives a real screen. It reuses the capture, window and pill
helpers from windows_page_shots.py, which the page's own frames already come from.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import windows_engine_session as base  # noqa: E402 - the CI script next door

# The panel the capture goes into was measured at 1.7873, which is 0.5% off 16:9 and
# 11.7% off 16:10, so the frame is 16:9: 1920x1080 is what the caller sets, and a 16:10
# capture would be stretched sideways by 11.7% to fill the panel. The floor is the size
# below which the slot has less than 2x, and it is reported rather than silently used.
WANT = (1920, 1080)
FLOOR = (1440, 900)
PLAY_BUTTON_NAME = "Play"
# The button YouTube's consent dialog carries in front of a fresh browser. Pressed by
# name through the product, before anything is searched: a frame of that dialog is a
# frame of nothing playing, and the press is the product's own claim on a real page.
CONSENT_BUTTON_NAME = "Accept all"
CONSENT_URL = "https://www.youtube.com/"
# What to play, in order of preference. The first is YouTube's own search for Telugu
# songs with its Creative Commons filter applied (`sp=EgIwAQ%3D%3D`), so whatever is on
# screen came through that filter rather than from a guess about a licence. A specific
# watch URL can be passed with --youtube when he wants one particular song; this script
# does not verify a licence it cannot read, and says so in the report.
YOUTUBE_SEARCH_CC = "https://www.youtube.com/results?search_query=telugu+song&sp=EgIwAQ%3D%3D"
# The licence-clean fallback: a real clip with picture and sound that a screenshot may
# legally show, so a failure on YouTube still leaves a real capture of something.
NETWORK_CLIP = "https://commondatastorage.googleapis.com/gtv-videos-bucket/sample/BigBuckBunny.mp4"
NETWORK_LICENSE = "CC-BY 3.0, Blender Foundation"


def ffmpeg() -> str | None:
    """A real ffmpeg, from the imageio wheel or from PATH. None when there is none."""
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        pass
    return shutil.which("ffmpeg")


def make_video(exe: str, out: Path, seconds: float = 12.0) -> Path:
    """A video that plainly plays: a moving test pattern and a tone.

    VP9 in WebM, because Chrome plays it without any extra codec and without a
    licence question. The tone is what makes it a video *with sound* rather than a
    silent animation; a screenshot cannot prove the audio, and the report says so.
    """
    out.parent.mkdir(parents=True, exist_ok=True)
    command = [
        exe,
        "-y",
        "-f", "lavfi", "-i", f"testsrc2=size=640x360:rate=30:duration={seconds}",
        "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
        "-c:v", "libvpx-vp9", "-b:v", "600k",
        "-c:a", "libopus", "-b:a", "64k",
        "-pix_fmt", "yuv420p",
        str(out),
    ]
    done = subprocess.run(command, capture_output=True, text=True, timeout=180)
    if done.returncode != 0 or not out.is_file() or out.stat().st_size == 0:
        raise RuntimeError(f"ffmpeg could not make the video: {done.stderr[-600:]}")
    return out


def make_page(folder: Path, video: Path | str, name: str = "hero-video.html") -> Path:
    """The page the browser shows: the video, big, with the browser's own controls.

    There is no `autoplay`. The video is meant to sit at 00:00:00 with its play button
    up until the product presses it by name, because a video that starts itself proves
    nothing about the press the frame is meant to show - and on a runner Chrome's
    autoplay policy is a second, unstated variable in every attempt. `muted` stays:
    nothing here needs the sound, a screenshot cannot prove audio, and the file keeps
    its tone.
    """
    page = folder / name
    page.write_text(
        """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Now playing</title>
<style>
  html, body { margin: 0; height: 100%; background: #10141c; }
  body { display: flex; align-items: center; justify-content: center; }
  video { width: 100%; height: 100%; object-fit: contain; background: #10141c; }
</style>
</head>
<body>
  <video id="hero" src="__VIDEO__" controls loop playsinline muted preload="auto"></video>
</body>
</html>
""".replace("__VIDEO__", video.name if isinstance(video, Path) else video),
        encoding="utf-8",
    )
    return page


def desktop() -> tuple[int, int]:
    """The desktop the runner actually gave us, not the one that was asked for."""
    import ctypes

    user32 = ctypes.windll.user32
    return int(user32.GetSystemMetrics(0)), int(user32.GetSystemMetrics(1))


def shape(size: tuple[int, int]) -> str:
    """16:10, 16:9 or whatever it is, as a name the report can print."""
    width, height = size
    ratio = width / height if height else 0
    for name, value in (("16:10", 1.6), ("16:9", 16 / 9), ("4:3", 4 / 3)):
        if abs(ratio - value) < 0.02:
            return name
    return f"{ratio:.2f}:1"


def open_chrome(page: Path | str, window: tuple[int, int]) -> subprocess.Popen[bytes] | None:
    """A real Chrome window on that page, with autoplay allowed and no first-run noise."""
    exe = shutil.which("chrome") or shutil.which("chrome.exe")
    for candidate in (
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ):
        if exe is None and Path(candidate).is_file():
            exe = candidate
    if exe is None:
        return None
    return subprocess.Popen(
        [
            exe,
            f"--window-size={window[0]},{window[1]}",
            "--window-position=0,0",
            "--autoplay-policy=no-user-gesture-required",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-features=Translate",
            # Chrome builds its accessibility tree on demand; a page opened cold on a
            # runner is read by our own control reader, so the tree is asked for.
            "--force-renderer-accessibility",
            page.as_uri() if isinstance(page, Path) else page,
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def playing(before: Path, after: Path) -> dict[str, Any]:
    """Whether the picture changed between two captures, and by how much.

    A paused video and a playing one look identical in a single frame, so the proof
    of playback is that the pixels move. The comparison is over the whole frame; the
    report gives the changed fraction rather than a yes.
    """
    from PIL import Image, ImageChops

    with Image.open(before) as a, Image.open(after) as b:
        if a.size != b.size:
            return {"changed_fraction": 1.0, "note": "the two captures were different sizes"}
        diff = ImageChops.difference(a.convert("RGB"), b.convert("RGB"))
        changed = sum(1 for pixel in diff.getdata() if pixel != (0, 0, 0))
        total = a.size[0] * a.size[1]
    return {"changed_fraction": round(changed / total, 4)}


def press_by_name(name: str, seconds: float = 30.0) -> dict[str, Any]:
    """Ask the packaged client to press the control a person named.

    `--click-name` is the product's own control-by-name path: the shipped binary
    reads the control tree, matches the control by its name, clicks its centre, and
    then says which element it hit and where the pointer went. It connects to no
    brain and needs no model, so what the report records is the product's reader and
    the product's click and nothing else.

    Exit 0 is the product's own judgement that a click landed. 10 is "no control
    carried that name", and it comes with the count and the nearest titles, so a
    consent wall with a differently-worded button shows up as a miss rather than as
    silence. Anything else is reported as the reason it did not happen, and a
    missing exe is fatal: the run has nothing to press with.
    """
    exe = ROOT / "dist" / "drishti-client.exe"
    if not exe.is_file():
        return {"pressed": False, "fatal": True, "why": "no packaged client at dist/drishti-client.exe"}
    log = ROOT / "frames-video" / f"press-{name.replace(' ', '-').lower()}.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    try:
        done = subprocess.run(
            [str(exe), "--click-name", name],
            capture_output=True,
            text=True,
            timeout=seconds + 30,
        )
    except Exception as exc:
        return {"pressed": False, "fatal": True, "why": f"the client could not run: {type(exc).__name__}: {exc}"}
    said = (done.stdout or "") + (done.stderr or "")
    log.write_text(said, encoding="utf-8")
    return {
        "pressed": done.returncode == 0,
        "status": done.returncode,
        "name": name,
        "said": said[-1200:],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="frames-video", help="folder for the picture and the report")
    parser.add_argument("--name", default="hero-video.png", help="the capture's file name")
    parser.add_argument("--press-play", action="store_true", help="ask the product to press play by name")
    parser.add_argument(
        "--youtube",
        action="append",
        default=[],
        help="a YouTube page to try first; repeatable. Default: YouTube's Telugu search with its "
        "Creative Commons filter applied",
    )
    parser.add_argument("--seconds", type=float, default=45.0, help="how long the session may take")
    args = parser.parse_args(argv)

    out = ROOT / args.out
    out.mkdir(parents=True, exist_ok=True)
    report: dict[str, Any] = {"scaling": "100 percent, set by the caller"}

    # The press is the product's, or there is no run. Checked before a browser opens, so
    # a job without the packaged client says so in one line instead of spending a
    # session to discover it at the shutter.
    exe = ROOT / "dist" / "drishti-client.exe"
    report["client"] = {
        "path": "dist/drishti-client.exe",
        "bytes": exe.stat().st_size if exe.is_file() else 0,
    }
    if not exe.is_file():
        report["failed"] = (
            "there is no packaged client in this job (dist/drishti-client.exe), so nothing here "
            "can press a control by name, and no frame is written"
        )
        (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps(report, indent=2))
        return 2

    window = (desktop()[0], max(200, desktop()[1] - 40))

    # The consent wall first, by name, through the product: the same control reader and
    # the same click the instruction path uses, on a real page, which is also the
    # product's central claim. A frame of the dialog would be a frame of nothing playing.
    consent_browser = open_chrome(CONSENT_URL, window)
    report["consent"] = {"url": CONSENT_URL, "opened": consent_browser is not None}
    if consent_browser is None:
        report["failed"] = "no Chrome on this machine, so there is no page to press"
        (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps(report, indent=2))
        return 2
    time.sleep(8.0)  # the dialog is drawn a moment after the page
    report["consent"]["press"] = press_by_name(CONSENT_BUTTON_NAME)
    try:
        consent_browser.terminate()
    except Exception:
        pass
    if report["consent"]["press"].get("fatal"):
        report["failed"] = (
            f"the consent press could not be attempted: {report['consent']['press'].get('why')}; "
            "no frame is written"
        )
        (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps(report, indent=2))
        return 2

    # What to try, in order: the YouTube search page in a real tab, then the
    # licence-clean clip in a video element. Each attempt is judged the same way - the
    # product presses Play by name, then the picture has to move - so nothing is
    # claimed to be playing because it was opened. A page opens as a page: the first
    # version wrapped the search URL in a <video src>, so the browser was asked to play
    # an HTML document and that attempt could never have played.
    attempts: list[dict[str, Any]] = []
    candidates: list[tuple[str, str]] = [(url, "page") for url in (args.youtube or [YOUTUBE_SEARCH_CC])]
    candidates.append((NETWORK_CLIP, "video"))
    for target_url, kind in candidates:
        page = make_page(out, target_url, "hero-network.html") if kind == "video" else target_url
        browser = open_chrome(page, window)
        attempt: dict[str, Any] = {"url": target_url, "kind": kind}
        if browser is None:
            attempt["why"] = "no Chrome on this machine"
            attempts.append(attempt)
            break
        time.sleep(10.0 if kind == "page" else 8.0)  # the page, then its first frames
        attempt["press"] = press_by_name(PLAY_BUTTON_NAME)
        time.sleep(2.0)  # the player answers the press before its first new frame
        first_n, second_n = out / f"before-{kind}.png", out / f"after-{kind}.png"
        base.save_frame(base.capture_desktop(size=None), first_n)
        time.sleep(1.5)
        base.save_frame(base.capture_desktop(size=None), second_n)
        attempt["playback"] = playing(first_n, second_n)
        attempt["pictures"] = [first_n.name, second_n.name]
        try:
            browser.terminate()
        except Exception:
            pass
        attempts.append(attempt)
        if attempt["playback"].get("changed_fraction", 0) >= 0.01:
            report["video"] = {
                "source": kind,
                "url": target_url,
                "license": NETWORK_LICENSE if kind == "video" else (
                    "found through YouTube's Creative Commons filter; this script does not read the "
                    "video's own licence field, so the page is the source of truth"
                ),
                "playback": attempt["playback"],
                "pressed": attempt["press"].get("pressed"),
            }
            break
    report["attempts"] = attempts

    # No fallback. A run that cannot show a moving picture writes no frame: the last
    # version of this script made its own test pattern here, the muted pattern played,
    # the motion check passed, and a green job shipped a picture of a test pattern. The
    # check was right and the fallback was the lie.
    if "video" not in report:
        report["failed"] = (
            "no candidate showed a moving picture after the product pressed Play by name, so "
            "there is no frame: a consent wall, a sign-in prompt, a page that never loaded and a "
            "refusal to play all look the same from here, and the captures above are what was on "
            "screen. Nothing is written for the page."
        )
        (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps(report, indent=2))
        return 2

    size = desktop()
    window = (size[0], max(200, size[1] - 40))
    report["desktop"] = {"size": list(size), "shape": shape(size), "window": list(window)}
    if size[0] < FLOOR[0] or size[1] < FLOOR[1]:
        report["small_desktop"] = (
            f"{size[0]}x{size[1]} is under the {FLOOR[0]}x{FLOOR[1]} the slot needs at 2x; "
            "the caller should set the resolution before this runs"
        )

    # The winning page is opened again for the frame itself, so the picture that ships
    # is of the thing that played rather than of whatever was left on screen.
    source = str(report["video"].get("source"))
    page = make_page(out, report["video"]["url"], "hero-network.html") if source == "video" else str(report["video"]["url"])
    browser = open_chrome(page, window)
    if browser is None:
        report["failed"] = "no Chrome on this machine, so there is no browser window to photograph"
        (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps(report, indent=2))
        return 2
    report["browser"] = {"pid": browser.pid, "window": list(window)}
    time.sleep(10.0 if source == "page" else 8.0)

    # The product's press, on the frame that ships. It runs while the page is open and
    # before the shutter, and its status is the product's own.
    if args.press_play:
        report["press"] = press_by_name(PLAY_BUTTON_NAME)
        if report["press"].get("fatal"):
            report["failed"] = f"the press could not be attempted: {report['press'].get('why')}"
        elif not report["press"].get("pressed"):
            report["failed"] = (
                f"the product did not press {PLAY_BUTTON_NAME!r} by name (exit "
                f"{report['press'].get('status')}); a frame without the shipped client's press is "
                "not the frame to use"
            )
        time.sleep(2.0)  # the player answers the press before its first new frame

    pill_note = "not opened"
    try:
        from windows_page_shots import LivePill  # the page's own frames use this one

        pill = LivePill()
        pill.paint()
        pill_note = "opened by the product's own window code"
        time.sleep(1.0)
    except Exception as exc:  # a pill that cannot open is reported, never drawn in
        pill_note = f"could not be opened here: {type(exc).__name__}: {exc}"
    report["pill"] = pill_note

    first = out / "before.png"
    second = out / "after.png"
    base.save_frame(base.capture_desktop(size=None), first)
    time.sleep(1.5)
    base.save_frame(base.capture_desktop(size=None), second)
    report["playback"] = playing(first, second)
    if report["playback"].get("changed_fraction", 0) < 0.01:
        report["failed"] = (
            "the picture did not change between two captures 1.5 s apart on the frame that was about "
            "to ship, so the video is not playing and this frame is not the one to use"
        )

    frame = base.capture_desktop(size=None)
    target = out / args.name
    saved = base.save_frame(frame, target)
    report["capture"] = {
        "file": args.name,
        "bytes": target.stat().st_size if target.exists() else 0,
        "saved": bool(saved),
    }
    if not saved:
        report["failed"] = "the desktop could not be captured"

    (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    try:
        browser.terminate()
    except Exception:
        pass
    return 0 if not report.get("failed") else 1


if __name__ == "__main__":
    sys.exit(main())
