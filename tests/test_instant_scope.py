"""The instant lane answers four languages and no others.

The languages are Telugu, Hindi, Tenglish and English - his own words, and the list is
closed. Spanish phrasings had accumulated in the shortcut table, which means a person
speaking Spanish got a local click where the model should have read the sentence, and
a person speaking anything else learned nothing about what the product understands.

So: the out-of-scope phrasings are gone, and these tests say both halves of that. The
removed ones no longer match, and the in-scope ones still do.
"""

from __future__ import annotations

import pytest

from drishti import instant


def matched(text: str, **kw: object) -> object:
    return instant.match(text, **kw)


@pytest.mark.parametrize(
    "said",
    [
        "abre la barra de búsqueda",
        "abre la barra de busqueda",
        "buscar en esta página",
        "buscar en la pagina",
        "ir atrás",
        "atrás",
        "vuelve atrás",
        "volver",
        "regresar",
        "ir adelante",
        "adelante",
        "avanzar",
        "recarga",
        "recargar",
        "actualiza la página",
        "actualizar esta pagina",
        "abre una nueva pestaña",
        "nueva pestaña",
        "deshacer",
        "deshace eso",
    ],
)
def test_the_spanish_phrasings_no_longer_match(said: str) -> None:
    assert matched(said, app="Google Chrome") is None, said


@pytest.mark.parametrize(
    ("said", "kind"),
    [
        ("scroll down", "scroll"),
        ("scroll up 2 notches", "scroll"),
        ("scroll down a page", "scroll"),
        ("open Notepad", "open"),
        ("click", "click"),
        ('type "hello"', "type"),
        ("press control+c", "press"),
        ("next tab", "press"),
        ("zoom in", "press"),
        ("undo", "press"),
        ("find", "press"),
        ("go back", "press"),
        ("reload", "press"),
        ("new tab", "press"),
    ],
)
def test_the_in_scope_phrasings_still_match(said: str, kind: str) -> None:
    got = matched(said, app="Google Chrome")
    assert got is not None, said
    assert got.kind == kind, said


def test_a_shortcut_still_needs_a_browser_and_undo_still_does_not() -> None:
    assert matched("find") is None
    assert matched("find", app="Google Chrome") is not None
    assert matched("undo") is not None
