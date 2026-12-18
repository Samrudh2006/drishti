"""`drishti capture-probe` says what the ladder can do on this machine."""

from __future__ import annotations

import json

import pytest

from drishti.cli import main


def test_probe_reports_every_rung(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["capture-probe"]) == 0
    out = json.loads(capsys.readouterr().out)
    rungs = out["rungs"]
    assert [r["name"] for r in rungs] == ["wgc", "printwindow", "bitblt", "dxgi", "mss"]
    # `current` names the rung that could actually serve here, not merely the
    # head of the list, so it has to be the first one reporting itself available.
    assert out["current"] == next(r["name"] for r in rungs if r["available"])


def test_probe_grab_fails_loudly_when_no_rung_can_see_a_screen(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The loud failure, on every host, instead of on the hosts without a screen.

    This used to skip on Windows and assume that everything else had no screen,
    which is false on a Mac and was only ever true of a headless Linux box. A
    ladder whose every rung refuses is the state the sentence is for, and it can be
    built anywhere - so the assertion now runs on Windows and macOS too, and it
    tests the message rather than the machine.
    """
    from drishti.capture import ladder as ladder_module

    def nothing_can_see(self: object, display: object, max_edge: int) -> None:
        # The sentence names every rung it tried, which is what makes it useful to
        # whoever reads it: "no usable frame" alone does not say what was attempted.
        rungs = getattr(self, "_rungs", [])
        raise ladder_module.CaptureUnavailable("; ".join(f"{r.name}: cannot see a screen" for r in rungs))

    monkeypatch.setattr(ladder_module.CaptureLadder, "grab", nothing_can_see)
    assert main(["capture-probe", "--grab"]) == 1
    out = capsys.readouterr().out
    assert out.startswith("no usable frame:")
    for rung in ("wgc", "printwindow", "bitblt", "dxgi", "mss"):
        assert f"{rung}:" in out


def test_a_grab_can_leave_the_frame_behind(tmp_path, monkeypatch) -> None:
    """The frame a probe prints numbers for is the frame it can write down.

    On a runner the numbers are a claim and the picture is the evidence, so `--out`
    has to write the frame the same call just measured - not grab a second one, which
    could be a different picture.
    """
    from PIL import Image

    from drishti import cli as cli_module
    from drishti.capture import win_capture

    grabbed: list[int] = []

    class OneFrame:
        current = "printwindow"

        def grab(self, display: object, max_edge: int) -> Image.Image:
            grabbed.append(1)
            return Image.new("RGB", (40, 30), (10, 20, 30))

        def describe(self) -> dict[str, object]:
            return {"current": self.current, "rungs": []}

    monkeypatch.setattr(win_capture, "default_ladder", lambda: OneFrame())
    out = tmp_path / "frames" / "frame.png"
    assert cli_module.main(["capture-probe", "--grab", "--out", str(out)]) == 0
    assert out.is_file(), "the probe printed a frame it did not write"
    with Image.open(out) as written:
        assert written.size == (40, 30)
    assert len(grabbed) == 1, "the probe grabbed a second frame instead of writing the one it measured"
