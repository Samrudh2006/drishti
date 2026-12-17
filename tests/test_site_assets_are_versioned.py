"""The page's asset URLs have to change when the files do.

The host caches everything under ``docs/assets/`` for a week (``docs/_headers``)
and no asset filename ever changes, so a stylesheet or a picture edited today is
invisible to a visitor who already holds the old copy. That is not hypothetical:
the page's own author looked at it on his phone and saw a week-old page, with a
circle where the mark now is, because his phone was still holding the old
stylesheet.

Every asset URL the page and its stylesheet reference therefore ends in
``?v=<first eight hex digits of that file's sha256>``. This test measures the
invariant two ways: it recomputes each hash here rather than trusting the tool
that wrote it, and it runs the tool again to prove a second run changes nothing.
A stamp that does not match its file, or a stamper that rewrites its own output
every time, both fail.
"""

from __future__ import annotations

import hashlib
import importlib.util
import re
from pathlib import Path
from types import ModuleType

DOCS = Path(__file__).resolve().parents[1] / "docs"
HTML = DOCS / "index.html"
CSS = DOCS / "assets" / "site.css"

HTML_REF = re.compile(r'(?:src|href|content)="((?:https://[^"/]+/)?assets/[^"?#]+)(?:\?v=([0-9a-f]{8}))?"')
CSS_REF = re.compile(r'url\("([^"?#]+)(?:\?v=([0-9a-f]{8}))?"\)')


# Only text assets are normalised: a PNG or a woff2 can legitimately contain the two bytes
# 0d 0a, and rewriting them would change a picture's hash. A stylesheet or a script is text
# in every checkout, and only a checkout is what varies.
TEXT_SUFFIXES = {".css", ".js", ".json", ".html", ".webmanifest", ".svg", ".txt"}


def digest(path: Path) -> str:
    """The hash the stamp has to be, computed here and not asked of the script.

    Line endings are normalised, because a checkout that converts LF to CRLF changes the
    bytes without changing the file: the same commit hashed differently on the Windows
    runner and failed this test while Linux passed.
    """
    data = path.read_bytes()
    if path.suffix.lower() in TEXT_SUFFIXES:
        data = data.replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()[:8]


def stamper() -> ModuleType:
    """The stamping script, imported without running it."""
    path = Path(__file__).resolve().parents[1] / "scripts" / "stamp_assets.py"
    spec = importlib.util.spec_from_file_location("stamp_assets", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_asset_the_page_loads_is_stamped_with_its_own_hash() -> None:
    """No reference to a file under assets/ goes out unstamped or stamped wrong."""
    text = HTML.read_text(encoding="utf-8")
    seen = 0
    for match in HTML_REF.finditer(text):
        raw, stamp = match.group(1), match.group(2)
        target = DOCS / "assets" / raw.split("assets/", 1)[1]
        assert target.is_file(), f"the page references a file that is not there: {raw}"
        assert stamp == digest(target), f"{raw} is stamped {stamp}, its file hashes to {digest(target)}"
        seen += 1
    assert seen >= 20, f"only {seen} asset references found; the page should have many more"


def test_every_file_the_stylesheet_loads_is_stamped_with_its_own_hash() -> None:
    """The stylesheet's own url() references carry their file's hash too."""
    text = CSS.read_text(encoding="utf-8")
    seen = 0
    for match in CSS_REF.finditer(text):
        raw, stamp = match.group(1), match.group(2)
        target = CSS.parent / raw
        assert target.is_file(), f"the stylesheet loads a file that is not there: {raw}"
        assert stamp == digest(target), f"{raw} is stamped {stamp}, its file hashes to {digest(target)}"
        seen += 1
    assert seen >= 3, f"only {seen} url() references found; the stylesheet loads fonts and a ground"


def test_stamping_twice_changes_nothing() -> None:
    """The page's link to the stylesheet hashes the stylesheet as it is afterwards.

    This is the trap the first version of the script fell into: it stamped the
    page against the stylesheet as it was *before* that run's own stamping, so
    every run rewrote the page and no run could ever say the tree was clean.
    """
    module = stamper()
    css = CSS.read_text(encoding="utf-8")
    assert module.stamp_css(css) == css
    html = HTML.read_text(encoding="utf-8")
    assert module.stamp_html(html) == html


def test_every_page_at_the_top_of_docs_is_stamped() -> None:
    """A page added later is stamped without editing the tool.

    compare.html was added on 17 Dec and the tool knew only index.html, so its
    link to the stylesheet was right only until the next edit of site.css: the
    host would then serve the old stylesheet from its week-long cache and the
    new page would render with whatever was there when it was written. The tool
    walks every page at the top of docs/ now, and this is the check that says so.
    """
    module = stamper()
    pages = sorted(DOCS.glob("*.html"))
    assert "index.html" in {page.name for page in pages}, "the page the tool was written for is missing"
    assert {page.name for page in module.pages()} == {page.name for page in pages}, (
        "the tool must walk every page at the top of docs/, not one named file"
    )

    for page in pages:
        text = page.read_text(encoding="utf-8")
        for match in HTML_REF.finditer(text):
            raw, stamp = match.group(1), match.group(2)
            target = DOCS / "assets" / raw.split("assets/", 1)[1]
            assert target.is_file(), f"{page.name} references a file that is not there: {raw}"
            assert stamp == digest(target), (
                f"{page.name}: {raw} is stamped {stamp}, its file hashes to {digest(target)}"
            )
        assert module.stamp_html(text) == text, f"a second run would rewrite {page.name}"


def test_the_stamp_moves_when_the_bytes_move() -> None:
    """A stamp is the file's hash, so different bytes cannot share one."""
    first = hashlib.sha256(b"one stylesheet").hexdigest()[:8]
    second = hashlib.sha256(b"another stylesheet").hexdigest()[:8]
    assert first != second
    assert digest(CSS) == hashlib.sha256(CSS.read_bytes()).hexdigest()[:8]
