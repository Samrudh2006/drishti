"""Stamp every asset URL the page references with a hash of the file it points at.

The host caches everything under ``/assets/`` for a week (``docs/_headers``), and
asset filenames never change, so a stylesheet or a picture edited today is
invisible to a visitor who already has the old one until that week is up. That
is not a theory: the page's own author looked at his phone and saw a week-old
page, with a circle where the mark now is, because his phone was holding the
stylesheet from before the change.

The stamp is the first eight hex digits of the file's own sha256. The URL
changes when the bytes change and only then, so:

* a visitor cannot be served a stale copy of anything the page references;
* a rollback is a revert, because the old bytes hash back to the old URL;
* the week-long cache stays, and it is now safe, because a new URL is a new
  entry and an unchanged file keeps its entry warm.

It walks every page at the top of ``docs/``, not one named file, so a page added
later is stamped without editing this tool. Run it after any change to a file
under ``docs/assets/``, before committing:

    python scripts/stamp_assets.py          # rewrite the URLs
    python scripts/stamp_assets.py --check  # exit 1 if anything is unstamped

The page's own test (``tests/test_site_assets_are_versioned.py``) runs the
``--check`` form, so a commit that forgets this step fails rather than shipping
a page that will look stale for a week.
"""

from __future__ import annotations

import hashlib
import re
import sys
from pathlib import Path

DOCS = Path(__file__).resolve().parents[1] / "docs"
HTML = DOCS / "index.html"  # the page this tool was first written for
CSS = DOCS / "assets" / "site.css"

# `assets/foo.png`, `assets/foo.png?v=abc12345`, `.../assets/foo.png?v=abc12345`
# in an attribute, and `url("foo.png")` / `url("foo.png?v=abc12345")` in a
# stylesheet, where the path is relative to the stylesheet's own folder.
QUERY = re.compile(r"\?v=[0-9a-f]{8}\b")
HTML_REF = re.compile(r'(?P<pre>\b(?:src|href|content)=")(?P<path>(?:https://[^"/]+/)?assets/[^"?#]+)(?P<q>\?v=[0-9a-f]{8})?(?P<post>")')
CSS_REF = re.compile(r'(?P<pre>url\(")(?P<path>[^"?#]+)(?P<q>\?v=[0-9a-f]{8})?(?P<post>"\))')


# Only text assets are normalised: a PNG or a woff2 can legitimately contain the two bytes
# 0d 0a, and rewriting them would change a picture's hash. A stylesheet or a script is text
# in every checkout, and only a checkout is what varies.
TEXT_SUFFIXES = {".css", ".js", ".json", ".html", ".webmanifest", ".svg", ".txt"}


def digest(path: Path) -> str:
    """The first eight hex digits of the file's sha256, with line endings normalised.

    A checkout that converts LF to CRLF changes the bytes, so a hash over raw bytes is a
    property of the machine rather than of the file: this test passed on Linux and failed
    on the Windows runner at the same commit. Normalising first makes the stamp mean the
    same thing everywhere, and .gitattributes pins these files to LF as well.
    """
    data = path.read_bytes()
    if path.suffix.lower() in TEXT_SUFFIXES:
        data = data.replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()[:8]


def stamp_css(text: str) -> str:
    """Stamp the files a stylesheet loads, which are relative to the stylesheet."""
    def one(match: re.Match[str]) -> str:
        target = CSS.parent / match.group("path")
        if not target.is_file():
            return match.group(0)
        return f'{match.group("pre")}{match.group("path")}?v={digest(target)}{match.group("post")}'

    return CSS_REF.sub(one, text)


def stamp_html(text: str) -> str:
    """Stamp the files the page loads, which are relative to the page."""
    def one(match: re.Match[str]) -> str:
        raw = match.group("path")
        relative = raw.split("assets/", 1)[1]
        target = DOCS / "assets" / relative
        if not target.is_file():
            return match.group(0)
        return f'{match.group("pre")}{raw}?v={digest(target)}{match.group("post")}'

    return HTML_REF.sub(one, text)


def pages() -> tuple[Path, ...]:
    """Every page the host serves from the top of docs/.

    The brand sheets under ``_brand/`` are references for a designer rather than
    pages the host publishes, and they reach the assets through a ``../`` path
    that this stamp does not read, so they are left alone on purpose.
    """
    return tuple(sorted(DOCS.glob("*.html")))


def main(argv: list[str]) -> int:
    check = "--check" in argv

    changed = []

    css_before = CSS.read_text(encoding="utf-8")
    css_after = stamp_css(css_before)
    if css_after != css_before:
        changed.append(CSS.relative_to(DOCS.parent))
        if not check:
            CSS.write_text(css_after, encoding="utf-8")

    # Every page is stamped after the stylesheet is written, because a page's own
    # link to the stylesheet hashes the stylesheet as it now is. In --check nothing
    # is written, so the hash it compares against is the one on disk.
    rewritten = []
    for page in pages():
        before = page.read_text(encoding="utf-8")
        after = stamp_html(before)
        if after == before:
            continue
        changed.append(page.relative_to(DOCS.parent))
        rewritten.append((page, after))

    if check:
        if changed:
            print("unstamped asset URLs in: " + ", ".join(str(p) for p in changed))
            print("run: python scripts/stamp_assets.py")
            return 1
        print("every asset URL carries the hash of the file it points at")
        return 0

    for page, after in rewritten:
        page.write_text(after, encoding="utf-8")
    print("stamped: " + (", ".join(str(p) for p in changed) if changed else "nothing to change"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
