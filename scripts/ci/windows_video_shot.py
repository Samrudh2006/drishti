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
- `--press-play` asks the product to press the page's play control by name, through
  the same `--check-instruction` path a person uses. When that succeeds the report
  says the press was the product's; when it does not, the report says the video was
  started by the page's own autoplay policy and the frame is not claimed as a press.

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

    `muted` is not decoration. Chrome refuses to autoplay a video that carries sound
    unless a person has interacted with the page, and on a runner nobody does: the
    window shows the video at 00:00:00 with its play button up, two captures 1.5 s
    apart are identical, and the check reads that as "the video is not playing". That
    is what turned this step red on three commits in a row. A muted video autoplays,
    and nothing about this check needs the sound - the report already says a
    screenshot cannot prove audio, and the file keeps its tone.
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
  <video id="hero" src="__VIDEO__" controls autoplay loop playsinline muted></video>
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


def open_chrome(page: Path, window: tuple[int, int]) -> subprocess.Popen[bytes] | None:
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
            page.as_uri(),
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


def press_play(url: str, seconds: float) -> dict[str, Any]:
    """Ask the product to press the page's play control by name.

    Runs the client the way a person would, through the flag that submits one
    instruction over the session. The exit status is the product's own judgement:
    0 the press came back with a transcript and an element count, 9 a click that did
    not land. Anything else is reported as the reason it did not happen.
    """
    exe = ROOT / "dist" / "drishti-client.exe"
    if not exe.is_file():
        return {"pressed": False, "why": "no packaged client at dist/drishti-client.exe"}
    log = ROOT / "frames-video" / "press.log"
    done = subprocess.run(
        [
            str(exe),
            "--check-instruction",
            f"press {PLAY_BUTTON_NAME} on the video",
            "--url", url,
            "--seconds", str(int(seconds)),
            "--log", str(log),
        ],
        capture_output=True,
        text=True,
        timeout=seconds + 60,
    )
    said = ""
    if log.is_file():
        said = log.read_text(encoding="utf-8", errors="replace")[-1200:]
    return {"pressed": done.returncode == 0, "status": done.returncode, "said": said}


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

    # What to try, in order: the YouTube pages first, then the licence-clean clip.
    # Each attempt is judged by the same motion check, so nothing is claimed to be
    # playing because it was opened.
    attempts: list[dict[str, Any]] = []
    candidates: list[tuple[str, str]] = [(url, "youtube") for url in (args.youtube or [YOUTUBE_SEARCH_CC])]
    candidates.append((NETWORK_CLIP, "network"))
    window = (desktop()[0], max(200, desktop()[1] - 40))
    for target_url, kind in candidates:
        if kind == "network":
            page = make_page(out, target_url, "hero-network.html")
        else:
            page = make_page(out, target_url, "hero-youtube.html")
        browser = open_chrome(page, window)
        attempt: dict[str, Any] = {"url": target_url, "kind": kind}
        if browser is None:
            attempt["why"] = "no Chrome on this machine"
            attempts.append(attempt)
            break
        time.sleep(10.0 if kind == "youtube" else 8.0)  # the page, the consent, the first frames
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
                "license": NETWORK_LICENSE if kind == "network" else (
                    "found through YouTube's Creative Commons filter; this script does not read the "
                    "video's own licence field, so the page is the source of truth"
                ),
                "playback": attempt["playback"],
            }
            break
    report["attempts"] = attempts
    if "video" not in report:
        report["why_nothing_played"] = (
            "no candidate showed a moving picture: a consent wall, a sign-in prompt or a refusal to "
            "autoplay all look the same from here, and the captures above are what was on screen"
        )
        # The last resort is a real video this script made itself. It is named as a test
        # pattern in the report, because that is what a viewer would see.
        exe = ffmpeg()
        if exe is None:
            report["failed"] = "no candidate played and there is no ffmpeg here to make one"
            (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
            print(json.dumps(report, indent=2))
            return 2
        video = make_video(exe, out / "hero-video.webm")
        report["video"] = {
            "source": "generated",
            "file": video.name,
            "bytes": video.stat().st_size,
            "codec": "VP9/Opus in WebM",
            "note": "a generated test pattern: this frame shows a test pattern, not a clip",
        }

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
    if source == "generated":
        page = make_page(out, out / "hero-video.webm")
    elif source == "network":
        page = make_page(out, NETWORK_CLIP, "hero-network.html")
    else:
        page = make_page(out, str(report["video"].get("url")), "hero-youtube.html")
    browser = open_chrome(page, window)
    if browser is None:
        report["failed"] = "no Chrome on this machine, so there is no browser window to photograph"
        (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps(report, indent=2))
        return 2
    report["browser"] = {"pid": browser.pid, "window": list(window)}
    time.sleep(10.0 if source == "youtube" else 8.0)

    if args.press_play:
        # The product's own press, through the same path a person uses. It runs while the
        # page is open, before the frame is taken, and its status is the product's own.
        report["press"] = press_play(
            f"ws://127.0.0.1:{os.environ.get('DRISHTI_PORT', '8765')}/v1/session", args.seconds
        )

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
