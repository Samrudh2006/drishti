"""Known Windows classes with empty titles must still carry their human app name."""

from __future__ import annotations

from drishti.structure.win_windows import _label_for


def test_cabinet_wclass_labels_as_file_explorer() -> None:
    label = _label_for("CabinetWClass")
    assert "File Explorer" in label
    assert "CabinetWClass" in label


def test_unknown_class_keeps_generic_label() -> None:
    assert _label_for("SomeCustomClass") == "a window (SomeCustomClass)"
    assert _label_for("") == "a window"
