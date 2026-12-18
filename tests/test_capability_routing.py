"""Capability routing: a document, a sheet, a deck or code never goes through a screen.

Independent testers all said the same thing - driving a browser or a desktop to
produce a document is the wrong route. This is the regression test for that.
"""

from __future__ import annotations

import pytest

from drishti.deliver import build, capability, route
from drishti.intent import classify, should_act

FILE_REQUESTS = [
    ("write a report in google docs", "docx"),
    ("make a document about the review", "docx"),
    ("create a deck about telugu", "pptx"),
    ("make slides for the standup", "pptx"),
    ("make a spreadsheet of my expenses", "xlsx"),
    ("make a csv of expenses", "csv"),
    ("write a python script to rename files", "py"),
    ("build a function that parses csv", "py"),
]


@pytest.mark.parametrize("request_text,kind", FILE_REQUESTS)
def test_a_file_request_routes_to_the_builder_never_to_the_screen(request_text: str, kind: str) -> None:
    assert capability(request_text) == kind
    assert route(request_text) == "artifact"


def test_a_screen_request_still_routes_to_the_screen() -> None:
    for text in ("open chrome and search for the weather", "click Save", "scroll down a bit"):
        assert route(text) == "screen"


def test_the_code_word_alone_is_not_a_request_to_write_code() -> None:
    assert route("check the code in the repo") == "screen"
    assert route("look at the script output") == "screen"


def test_a_docs_request_produces_zero_screen_actions(tmp_path, monkeypatch) -> None:
    """The regression test the review asked for: a Docs request must not touch a screen."""
    calls: list[str] = []

    def no_screen(instruction: str) -> dict[str, object]:
        calls.append(instruction)
        raise AssertionError("a screen action was taken for a document request")

    from drishti import cli

    monkeypatch.setattr(cli, "_screen_runner", no_screen)
    assert cli.main(["do", "write a report in google docs about the review", "--out", str(tmp_path)]) == 0
    assert calls == []
    built = list(tmp_path.glob("*.docx"))
    assert built and built[0].stat().st_size > 0


def test_the_builder_actually_writes_the_file(tmp_path) -> None:
    artifact = build("write a python script to rename files", tmp_path, kind="py")
    assert artifact.path.suffix == ".py"
    assert artifact.path.stat().st_size > 0


def test_a_file_request_is_still_an_instruction_to_the_gate() -> None:
    intent = classify("make a spreadsheet of my expenses")
    assert should_act(intent) is True


# --- sheets are real workbooks ------------------------------------------------


def test_a_sheet_request_makes_a_real_xlsx(tmp_path) -> None:
    from openpyxl import load_workbook

    artifact = build("make a spreadsheet of my expenses", tmp_path, kind="xlsx")
    assert artifact.path.suffix == ".xlsx"
    book = load_workbook(artifact.path)
    sheet = book.active
    assert sheet.max_row > 1
    assert sheet.cell(row=1, column=1).value  # a title row, not an empty sheet


def test_a_sheet_request_routes_to_xlsx_not_csv() -> None:
    assert capability("make a spreadsheet of my expenses") == "xlsx"
    assert route("make a spreadsheet of my expenses") == "artifact"


def test_a_request_that_names_a_screen_verb_is_not_a_file() -> None:
    """`open google sheets and add a row` used to build an xlsx.

    It names an app and an action in it, so it is a screen task: building a local
    workbook for it answers a question nobody asked, and leaves the person with a file
    where their sheet should have a row. The making verb is what tells the two apart -
    "make a spreadsheet" is a file, "open ... and add a row" is not.
    """
    assert route("open google sheets and add a row") == "screen"
    assert route("make a spreadsheet of my expenses") == "artifact"


def test_csv_is_still_available_when_it_is_asked_for_by_name() -> None:
    assert capability("make a csv of expenses") == "csv"
    assert capability("export it as csv") == "csv"


def test_the_xlsx_writer_puts_a_row_per_line(tmp_path) -> None:
    from openpyxl import load_workbook

    path = tmp_path / "t.xlsx"
    from drishti.deliver import write_xlsx

    write_xlsx(path, "Expenses", [("March", ["rent | 20000", "food | 4500"])])
    sheet = load_workbook(path).active
    values = [tuple(cell for cell in row if cell is not None) for row in sheet.iter_rows(values_only=True)]
    assert ("rent", 20000) in values or ("rent", "20000") in values
    assert ("food", 4500) in values or ("food", "4500") in values
