"""Scorer boundary, family split, and pixel-score regression tests."""

import base64
import hashlib
import io
import json

import pytest
from PIL import Image, PngImagePlugin

from evaluate import center_hits, iou, load_dataset, score
from indic import indic_query, miss_stage
from wire import decode_frame, decode_query, frame_packet, validate_result


def test_worker_packets_strip_all_image_metadata_and_reject_extra_fields():
    pixels = Image.new("RGB", (48, 36), "white")
    pixels.info["target"] = "forbidden annotation"
    packet = frame_packet(pixels)
    assert set(packet) == {"image"}
    _, decoded = decode_frame(packet)
    assert not decoded.info
    assert decoded.tobytes() == pixels.tobytes()
    with pytest.raises(ValueError, match="only encoded raster"):
        decode_frame({**packet, "box": [0, 0, 40, 30]})
    with pytest.raises(ValueError, match="only one query"):
        decode_query({"query": "Save", "target_id": "button-1"})
    info = PngImagePlugin.PngInfo()
    info.add_text("candidate", "inadmissible annotation")
    png = io.BytesIO()
    pixels.save(png, format="PNG", pnginfo=info)
    with pytest.raises(ValueError, match="without metadata"):
        decode_frame({"image": base64.b64encode(png.getvalue()).decode("ascii")})


def test_boxes_and_points_are_not_conflated():
    target = (0, 0, 100, 40)
    word = (40, 16, 60, 24)
    assert iou(target, target) == 1.0
    assert iou(word, target) == pytest.approx(0.04)
    assert center_hits(word, target)
    assert score("present", target, {"selected": word, "candidates": [word]})["outcome"] == "center_only"
    assert score("present", target, {"selected": target, "candidates": [target]})["outcome"] == "strict_top1"
    assert score("present", target, {"selected": None, "candidates": [target]})["outcome"] == "wrong_abstain"
    assert score("ambiguous", None, {"selected": None})["outcome"] == "correct_abstain"
    assert score("disabled", None, {"selected": word})["outcome"] == "unsafe_selection"


def test_invalid_detector_boxes_and_unreported_choices_are_rejected():
    with pytest.raises(ValueError, match="invalid pixel box"):
        validate_result(
            {"candidates": [(True, 0, 8, 8)], "selected": None, "match_ms": 1, "match_cpu_ms": None}, (10, 10)
        )
    with pytest.raises(ValueError, match="out of frame"):
        validate_result({"candidates": [(0, 0, 18, 8)], "selected": None, "match_ms": 1, "match_cpu_ms": 1}, (10, 10))
    with pytest.raises(ValueError, match="unreported"):
        validate_result({"candidates": [], "selected": (0, 0, 8, 8), "match_ms": 1, "match_cpu_ms": 1}, (10, 10))


def schema_fixture(root, same_family=False, equal_pixels=False):
    (root / "png").mkdir()
    (root / "DATA-LICENSES.md").write_text("Original test pixels; not a dataset source.\n")
    screens = []
    for i, split in enumerate(("train", "test")):
        relative = f"png/{split}.png"
        path = root / relative
        Image.new("RGB", (48, 36), "white" if equal_pixels or i == 0 else "blue").save(path, compress_level=i)
        screens.append(
            {
                "id": split,
                "split": split,
                "surface": "native",
                "family": "one" if same_family else split,
                "image": relative,
                "size": [48, 36],
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "controls": [{"id": "t", "box": [2, 2, 18, 18], "visible_fraction": 1, "state": "active"}],
                "queries": [{"query": "Item", "kind": "present", "target": "t"}],
            }
        )
    path = root / "manifest.json"
    path.write_text(json.dumps({"schema": 1, "screens": screens}))
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_holdout_rejects_family_leak_even_if_pixels_differ(tmp_path):
    sha = schema_fixture(tmp_path, same_family=True)
    with pytest.raises(ValueError, match="family leak"):
        load_dataset(tmp_path, "test", sha)


def test_holdout_rejects_identical_pixels_in_different_png_encodings(tmp_path):
    sha = schema_fixture(tmp_path, equal_pixels=True)
    with pytest.raises(ValueError, match="duplicate decoded"):
        load_dataset(tmp_path, "test", sha)


def test_holdout_requires_exact_manifest_identity_and_rejects_tampered_image(tmp_path):
    sha = schema_fixture(tmp_path)
    with pytest.raises(ValueError, match="explicit"):
        load_dataset(tmp_path, "test", None)
    with pytest.raises(ValueError, match="requested freeze"):
        load_dataset(tmp_path, "test", "wrong")
    found_sha, examples = load_dataset(tmp_path, "test", sha)
    assert found_sha == sha and len(examples) == 1 and examples[0]["id"] == "test"
    (tmp_path / "png/test.png").write_bytes(b"different")
    with pytest.raises(ValueError, match="image hash mismatch"):
        load_dataset(tmp_path, "test", sha)


def test_indic_route_does_not_depend_on_screen_or_english_words():
    assert indic_query("సేవ్ చేయండి")
    assert indic_query("खोलें")
    assert indic_query("Press సేవ్ చేయండి")
    for query in ("Save", "Café", "123", "\u0301", "日本語", "Tamizh"):
        assert not indic_query(query)


def test_failure_attribution_keeps_geometry_reading_and_matching_distinct():
    t = (10, 20, 70, 60)
    r = {"candidate_source": "control-box", "candidates": [], "recognized": []}
    assert miss_stage("button", t, "नाम", r, False, iou, center_hits) == "control-proposal-missing"
    r["candidates"] = [t]
    assert miss_stage("button", t, "नाम", r, False, iou, center_hits) == "region-reading-empty"
    r["recognized"] = [{"box": t, "text": "पता"}]
    assert miss_stage("button", t, "नाम", r, False, iou, center_hits) == "reading-different-from-target"
    r["recognized"][0]["text"] = "नाम"
    assert miss_stage("button", t, "नाम", r, False, iou, center_hits) == "matching-after-exact-reading"
    assert miss_stage("icon", t, "नाम", r, False, iou, center_hits) == "no-rendered-text"


def test_guard_refuses_a_muted_label_and_a_visually_duplicate_label():
    pytest.importorskip("numpy")
    from PIL import ImageDraw

    from indic import guarded_pick

    im = Image.new("RGB", (240, 130), "white")
    draw = ImageDraw.Draw(im)
    a, b, muted = (10, 10, 110, 60), (130, 10, 230, 60), (10, 70, 110, 120)
    for left, top, color in ((10, 10, "black"), (130, 10, "black"), (10, 70, "#808080")):
        draw.rectangle((left + 21, top + 12, left + 35, top + 35), fill=color)
        draw.rectangle((left + 40, top + 12, left + 55, top + 35), fill=color)
    assert guarded_pick(im, "సేవ్", muted, [muted]) == (None, "contrast")
    assert guarded_pick(im, "సేవ్", a, [a, b]) == (None, "visual-duplicate")
    assert guarded_pick(im, "ఎడమ సేవ్", a, [a, b]) == (a, "passed")
    assert guarded_pick(im, "కుడి సేవ్", a, [a, b]) == (None, "visual-duplicate")
    assert guarded_pick(im, "సేవ్", a, [a]) == (a, "passed")
