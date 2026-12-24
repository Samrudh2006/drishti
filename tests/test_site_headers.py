"""The site's own security headers, and the one thing that can silently break them.

A security product's page is read by people who then check it. `docs/_headers` is what
Cloudflare Pages and Netlify send with every response: the five headers a scanner asks
for, and a Content-Security-Policy whose `script-src` allows exactly the one inline script
the page carries.

That hash is the fragile part. Edit the inline script and the browser silently stops
running it - the page still renders, so nothing looks wrong - unless the hash is updated
with it. So the hash is computed here from `docs/index.html` and compared with the one in
the file: the test fails on the edit rather than the page failing in a browser.
"""

from __future__ import annotations

import base64
import hashlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HEADERS = ROOT / "docs" / "_headers"
INDEX = ROOT / "docs" / "index.html"

REQUIRED = (
    "Content-Security-Policy",
    "X-Frame-Options",
    "X-Content-Type-Options",
    "Referrer-Policy",
    "Permissions-Policy",
)


def block_for_every_path() -> str:
    """The `/*` section of the headers file: the one that answers for the whole site."""
    text = HEADERS.read_text(encoding="utf-8")
    sections = re.split(r"^(?=\S)", text, flags=re.M)
    for section in sections:
        if section.startswith("/*"):
            return section
    raise AssertionError("docs/_headers has no /* section, so the site sends no headers")


def test_every_header_a_scanner_asks_for_is_sent() -> None:
    block = block_for_every_path().lower()
    for header in REQUIRED:
        assert header.lower() in block, f"{header} is not in the /* section of docs/_headers"


def test_the_page_cannot_be_framed_or_sniffed() -> None:
    block = block_for_every_path().lower()
    assert "x-frame-options: deny" in block
    assert "frame-ancestors 'none'" in block
    assert "x-content-type-options: nosniff" in block


def inline_script_hashes() -> list[str]:
    """The hash a browser computes for each inline executable script on the page."""
    html = INDEX.read_text(encoding="utf-8")
    blocks = re.findall(r"<script(?![^>]*\bsrc=)(?![^>]*\btype=)[^>]*>(.*?)</script>", html, re.S)
    return [base64.b64encode(hashlib.sha256(block.encode("utf-8")).digest()).decode() for block in blocks]


def test_the_csp_allows_the_pages_own_inline_script() -> None:
    """The hash in the policy is the hash of the script the page actually carries."""
    block = block_for_every_path()
    policy = next(
        line.split(":", 1)[1].strip()
        for line in block.splitlines()
        if line.strip().lower().startswith("content-security-policy")
    )
    allowed = set(re.findall(r"'sha256-([A-Za-z0-9+/=]+)'", policy))
    assert allowed == set(inline_script_hashes()), (
        "the CSP's script hash does not match docs/index.html: edit the inline script and the "
        "policy together, or the browser will refuse to run it while the page still renders"
    )
