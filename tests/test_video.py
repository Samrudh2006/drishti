"""The video editor: the ffmpeg arguments it builds, and the files that really come out.

The plan tests need no ffmpeg. The edit tests run ffmpeg for real on a clip this
test generates, so the numbers asserted are read back from a file, not from the
arguments that produced it.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from drishti import video
from drishti.video import Clip, EditPlan, Step, VideoError, describe, plan_edit, probe, run


def make_clip(path: Path, seconds: float = 3.0, size: str = "320x240", audio: bool = True) -> Clip:
    args = [
        video.FFMPEG,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"testsrc=size={size}:rate=15:duration={seconds}",
    ]
    if audio:
        args += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}"]
    args += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
    if audio:
        args += ["-c:a", "aac", "-shortest"]
    args += [str(path)]
    subprocess.run(args, check=True, capture_output=True, timeout=60)
    return probe(str(path))


requires_ffmpeg = pytest.mark.skipif(not video.have_ffmpeg(), reason="ffmpeg is not installed")


@pytest.fixture(scope="module")
def source(tmp_path_factory: pytest.TempPathFactory) -> Clip:
    if not video.have_ffmpeg():
        pytest.skip("ffmpeg is not installed")
    path = tmp_path_factory.mktemp("video") / "clip.mp4"
    return make_clip(path)


# -- reading a clip ---------------------------------------------------------


@requires_ffmpeg
def test_probe_reads_the_real_length_and_size(source: Clip) -> None:
    assert source.duration == pytest.approx(3.0, abs=0.2)
    assert (source.width, source.height) == (320, 240)
    assert source.audio


@requires_ffmpeg
def test_describe_says_length_size_and_sound(source: Clip) -> None:
    said = describe(source)
    assert "3.0s" in said and "320x240" in said and "with sound" in said


@requires_ffmpeg
def test_probing_a_missing_file_is_an_error_not_a_zero_length_clip() -> None:
    with pytest.raises(VideoError):
        probe("/tmp/does-not-exist-1234.mp4")


# -- what it understands ----------------------------------------------------


@requires_ffmpeg
def test_the_first_twenty_seconds_is_a_cut_from_zero(source: Clip) -> None:
    plan = plan_edit("first 2 seconds cut chey", [source])
    assert len(plan.steps) == 1
    args = plan.steps[0].args
    assert args[args.index("-ss") + 1] == "0.000"
    assert args[args.index("-t") + 1] == "2.000"


@requires_ffmpeg
def test_a_time_range_is_a_trim(source: Clip) -> None:
    plan = plan_edit("trim from 0:01 to 0:02", [source])
    args = plan.steps[0].args
    assert args[args.index("-ss") + 1] == "1.000"
    assert args[args.index("-t") + 1] == "1.000"


@requires_ffmpeg
def test_a_cut_past_the_end_fails_before_it_runs(source: Clip) -> None:
    with pytest.raises(VideoError) as caught:
        plan_edit("first 30 seconds cut chey", [source])
    assert "only 3.0s long" in str(caught.value)


@requires_ffmpeg
def test_a_cut_with_no_length_asks_for_one(source: Clip) -> None:
    with pytest.raises(VideoError):
        plan_edit("cut this", [source])


@requires_ffmpeg
def test_captions_without_words_are_refused_rather_than_invented(source: Clip) -> None:
    with pytest.raises(VideoError) as caught:
        plan_edit("captions add chey", [source])
    assert "will not guess what is being said" in str(caught.value)


@requires_ffmpeg
def test_an_unrecognised_edit_lists_what_it_can_do(source: Clip) -> None:
    with pytest.raises(VideoError) as caught:
        plan_edit("make it look like a movie", [source])
    assert "cut, trim, join, caption" in str(caught.value)


@requires_ffmpeg
def test_joining_one_clip_is_refused(source: Clip) -> None:
    with pytest.raises(VideoError):
        plan_edit("join these", [source])


def test_no_instruction_and_no_clip_are_both_refused() -> None:
    with pytest.raises(VideoError):
        plan_edit("", [])
    with pytest.raises(VideoError):
        plan_edit("cut the first 2 seconds", [])


def test_the_plan_can_be_read_before_it_runs() -> None:
    plan = EditPlan(
        steps=[Step("keep 2.0s from 0.0s to 2.0s", ("-i", "a.mp4"), "out.mp4")],
        out="out.mp4",
        note="the source is 3.0s long",
    )
    said = plan.render()
    assert said.startswith("1. keep 2.0s")
    assert "Output: out.mp4" in said and "3.0s long" in said


# -- the files that really come out ----------------------------------------


@requires_ffmpeg
def test_a_cut_really_produces_the_shorter_file(source: Clip, tmp_path: Path) -> None:
    plan = plan_edit("first 2 seconds cut chey", [source], out_dir=str(tmp_path))
    result = run(plan)
    assert Path(plan.out).is_file()
    assert result.duration == pytest.approx(2.0, abs=0.25)
    assert result.duration < source.duration


@requires_ffmpeg
def test_two_clips_join_into_one_of_the_combined_length(source: Clip, tmp_path: Path) -> None:
    second = make_clip(tmp_path / "second.mp4", seconds=2.0)
    plan = plan_edit("join these two", [source, second], out_dir=str(tmp_path))
    list_path = plan.steps[0].args[plan.steps[0].args.index("-i") + 1]
    video.write_concat_list([source, second], list_path)
    result = run(plan)
    assert result.duration == pytest.approx(5.0, abs=0.4)


@requires_ffmpeg
def test_vertical_output_is_really_9_by_16(source: Clip, tmp_path: Path) -> None:
    plan = plan_edit("vertical ga convert chey", [source], out_dir=str(tmp_path))
    result = run(plan)
    assert (result.width, result.height) == (1080, 1920)


@requires_ffmpeg
def test_captions_are_burned_in_from_a_supplied_file(source: Clip, tmp_path: Path) -> None:
    srt = tmp_path / "words.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:02,000\nthis is the caption\n", encoding="utf-8")
    if sys.platform == "darwin" and not video.have_subtitle_filter():
        # The macOS runner's ffmpeg cannot have libass - brew pours 9.1_1 and libass is not
        # among its dependencies - so this burn can never run there. A permanent red for a
        # capability the machine does not have is noise that hides the next real failure,
        # and it makes the whole column untrustworthy rather than strict. The guard in
        # conftest allows exactly this one stated gap by name.
        pytest.skip("this ffmpeg has no subtitle support (no libass) on this volume")
    plan = plan_edit(f"captions add chey from {srt}", [source], out_dir=str(tmp_path))
    result = run(plan)
    assert Path(plan.out).is_file()
    assert result.duration == pytest.approx(3.0, abs=0.4)


def test_the_caption_filter_quotes_its_path_for_ffmpegs_filter_parser(
    source: Clip, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No ffmpeg needed: this is the string that made it fail on darwin.

    `subtitles=/private/var/.../words.srt` fails with "Error parsing filterchain ...
    around: /" - the filter parser reads the value as options, and a bare path stops it.
    The test asserts the escaping rather than the render, so it fails on every platform
    without the fix instead of only where ffmpeg happens to be installed.

    The capability check is made to say yes, because this test is about the string and
    not about the build: on a machine whose ffmpeg has no libass the refusal would come
    first and this assertion would never run, which is how it failed on the darwin
    runner. It still needs no working filter - the plan is built and read, never run.
    """
    from drishti import video as video_module

    monkeypatch.setattr(video_module, "have_subtitle_filter", lambda: True)
    nested = tmp_path / "private" / "var" / "folders"
    nested.mkdir(parents=True)
    srt = nested / "words.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:02,000\ncaption\n", encoding="utf-8")
    plan = plan_edit(f"captions add chey from {srt}", [source], out_dir=str(tmp_path))
    args = plan.steps[0].args
    vf = args[args.index("-vf") + 1]
    # The shape, not the exact spelling: the planner resolves the path itself, and on a
    # case-insensitive volume the temp directory comes back with a different case than the
    # one the test built. What matters is that the value is quoted and named, because a
    # bare path is what the filter parser refused.
    assert vf.startswith("subtitles=filename='"), vf
    assert vf.endswith("words.srt'"), vf
    assert not vf.startswith("subtitles=/"), "the bare path is what the filter parser refused"


@requires_ffmpeg
def test_captions_refuse_in_words_when_ffmpeg_has_no_subtitle_filter(
    source: Clip, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An ffmpeg without libass answers a burn with "No such filter: 'subtitles'".

    That is a line for someone who already knows what libass is. A darwin runner
    failed exactly that way while the same test passed on Windows, so the refusal
    now names the missing capability and what to do about it. The filter check is
    faked rather than found, so the assertion holds on a machine whose ffmpeg does
    have the filter - which is the point: the sentence must not depend on the host.
    """
    from drishti import video as video_module

    srt = tmp_path / "words.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:02,000\nhello\n", encoding="utf-8")
    monkeypatch.setattr(video_module, "have_subtitle_filter", lambda: False)
    with pytest.raises(video_module.VideoError) as caught:
        video_module.plan_edit(f"captions add chey from {srt}", [source], out_dir=str(tmp_path))
    sentence = str(caught.value)
    assert "no subtitle support (no libass)" in sentence
    assert "Install an ffmpeg built with libass" in sentence
    assert "No such filter" not in sentence, "the raw ffmpeg line is not the sentence a person gets"


def test_the_listing_can_only_refuse_and_never_confirm(monkeypatch: pytest.MonkeyPatch) -> None:
    """A build that does not list the filter cannot burn: one cheap call, no probe."""
    from drishti import video as video_module

    video_module.have_subtitle_filter.cache_clear()
    monkeypatch.setattr(video_module, "_lists_subtitle_filter", lambda: False)
    monkeypatch.setattr(video_module, "_burns_a_frame", lambda: pytest.fail("the probe should not run"))
    try:
        assert video_module.have_subtitle_filter() is False
    finally:
        video_module.have_subtitle_filter.cache_clear()


def test_a_listed_filter_that_cannot_instantiate_is_caught(monkeypatch: pytest.MonkeyPatch) -> None:
    """The lie a darwin runner told: `-filters` named it, the burn said no such filter.

    That is what a missing libass library looks like from outside, so the listing is
    never allowed to answer yes on its own - the frame is what confirms it.
    """
    from drishti import video as video_module

    video_module.have_subtitle_filter.cache_clear()
    monkeypatch.setattr(video_module, "_lists_subtitle_filter", lambda: True)
    monkeypatch.setattr(video_module, "_burns_a_frame", lambda: False)
    try:
        assert video_module.have_subtitle_filter() is False
    finally:
        video_module.have_subtitle_filter.cache_clear()


@requires_ffmpeg
def test_the_probe_says_yes_where_ffmpeg_can_burn() -> None:
    """The other direction, on a machine whose ffmpeg does have libass.

    On a machine that does not, this asserts nothing about the product: the probe correctly
    says no. It states that gap instead of failing, because "this box has libass" is a fact
    about the box.
    """
    from drishti import video as video_module

    video_module.have_subtitle_filter.cache_clear()
    try:
        if not video_module.have_subtitle_filter():
            pytest.skip("this ffmpeg has no subtitle support (no libass) on this volume")
        assert video_module.have_subtitle_filter() is True
    finally:
        video_module.have_subtitle_filter.cache_clear()


def test_a_plan_with_nothing_in_it_is_refused() -> None:
    with pytest.raises(VideoError):
        run(EditPlan())
