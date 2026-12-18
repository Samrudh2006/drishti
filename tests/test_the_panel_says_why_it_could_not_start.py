"""A failure reaches the person on the panel, not in a box over a window that vanishes.

He installed v0.1.4, and the complaint was that the thing on screen did not tell him what
happened. On a brain that will not start the sentence went to `trouble.say`, which draws a
message box - and until `2fd3208` it could not even draw that, because a windowed build's
stream was a wrapper over NUL and the box path never ran.

The panel is our window and it can paint a line, so the line goes there: the panel alone,
held long enough to read, and the process ends with it. The box is what happens when there
is no panel to paint on.
"""

from __future__ import annotations

from typing import Any

from drishti.client import __main__ as entry


class Panel:
    def __init__(self, works: bool = True) -> None:
        self.works = works
        self.said: list[str] = []

    def say(self, sentence: str) -> bool:
        self.said.append(sentence)
        return self.works


def test_the_sentence_goes_on_the_panel(monkeypatch: Any) -> None:
    said: list[str] = []
    monkeypatch.setattr("drishti.client.trouble.say", said.append)
    panel = Panel()

    entry._report_failure(panel, "the brain did not answer at ws://127.0.0.1:8765", hold=0.0)

    assert panel.said == ["the brain did not answer at ws://127.0.0.1:8765"]
    assert said == [], "a box was drawn over the panel that was already saying it"


def test_with_no_panel_the_sentence_goes_where_it_always_did(monkeypatch: Any) -> None:
    said: list[str] = []
    monkeypatch.setattr("drishti.client.trouble.say", said.append)

    entry._report_failure(None, "the brain did not answer", hold=0.0)

    assert said == ["the brain did not answer"], "a run with no panel said nothing at all"


def test_a_panel_that_cannot_paint_falls_back_to_the_box(monkeypatch: Any) -> None:
    said: list[str] = []
    monkeypatch.setattr("drishti.client.trouble.say", said.append)

    entry._report_failure(Panel(works=False), "the brain did not answer", hold=0.0)

    assert said == ["the brain did not answer"], "the sentence was lost between the two"
