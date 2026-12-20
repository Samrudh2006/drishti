"""Keep claims on the comparison page tied to the run or publication they describe."""

import html
import re
from pathlib import Path

PAGE = (Path(__file__).resolve().parents[1] / "docs" / "compare.html").read_text(encoding="utf-8")


def prose(markup: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", markup)).split())


def section(name: str) -> str:
    start = PAGE.index(f'id="{name}"')
    return PAGE[start:PAGE.index("</section>", start)]


def rows(markup: str) -> list[str]:
    return re.findall(r"<tr>(.*?)</tr>", markup, flags=re.S)


def test_no_upstream_label() -> None:
    assert not re.search(r"\bupstream\b", html.unescape(PAGE), flags=re.I)


def test_linux_named_control_result_is_not_denied_elsewhere() -> None:
    named_trial, = (prose(row) for row in rows(section("run")) if "the documented named command" in row)
    assert all(value in named_trial for value in ("--click-name Save", "No key, no model", "1/0 S/C", "0.201 s"))

    named = r"(?:click[- ](?:by[- ])?name|by[- ]name|named[- ](?:control|click|command))"
    denied = r"(?:Windows[- ]only|only (?:on|for) Windows|unmeasured|not (?:yet )?measured|never measured)"
    for block in re.findall(r"<(?:p|li|td)\b[^>]*>(.*?)</(?:p|li|td)>", PAGE, flags=re.S):
        for sentence in re.split(r"(?<=[.!?])\s+|;\s+", prose(block)):
            if re.search(named, sentence, flags=re.I):
                assert not re.search(denied, sentence, flags=re.I), sentence
                assert not re.search(r"\b(?:will not|does not|cannot|doesn.t) (?:press|click|act)", sentence, re.I), sentence
    assert "A real task still needs a key" not in PAGE
    assert "Ours stops at a key for real work" not in PAGE


def test_external_measurements_keep_their_named_sources() -> None:
    # The numeric trials and published benchmarks use different sources. In particular,
    # the Linux simulation count is an app log, not the vendor's first-run demo or a click count.
    run, sources, bench = (section(name) for name in ("run", "sources", "benchmarks"))
    assert all(term in run for term in ("Five simulated acknowledgements", "app’s own log", "0.060 s",
                                        "the app reported 1.98 s", "the app reported 2.33 s"))
    assert all(term in sources for term in ("docs/RUNS.md", "v0.6.2/docs/getting-started.md",
                                            "v0.9.4/docs/commands.md", "ollama.com/library/qwen3-vl:2b"))
    for score, citation in (
        ("19.5%", "arxiv.org/abs/2409.08264"), ("74.5%", "arxiv.org/abs/2409.08264"),
        ("63.5%", "arxiv.org/abs/2601.07779"), ("86.0%", "https://osworld-v1.xlang.ai/"),
        ("72.36%", "https://osworld-v1.xlang.ai/"), ("12.24%", "https://osworld-v1.xlang.ai/"),
        ("90.19%", "benchmarkingagents.com/osworld/"), ("90.19%", "benchmarks/osworld-verified/"),
        ("18.9%", "arxiv.org/abs/2504.07981"), ("85.7%", "gui-agent.github.io/grounding-leaderboard/"),
    ):
        assert score in bench
        assert any(score in item and citation in item for item in re.findall(r"<li>(.*?)</li>", sources, re.S))
    assert 'Its <code>BENCHMARKS.md</code> reports' in bench  # unnamed agent; no identifying link
    for score, citation in (("92.7%", "benchlm.ai"), ("93.3%", "static.hf.space")):
        assert any(score in p and citation in p for p in re.findall(r"<p>(.*?)</p>", bench, re.S))

    fields = rows(section("field"))
    for value, citation in (
        ("5.74 ms", "DeskDive’s published benchmark"), ("10.74 ms", "DeskDive’s published benchmark"),
        ("0.95 s", "its README"), ("99", "its README"), ("820 ms", "BENCHMARKS.md"),
        ("1.9 GB", "trial 6"), ("87%", "BENCHMARKS.md"), ("266 ms", "docs/fast-voice.md"),
        ("702 Swift", "repository at"), ("32,239", "GitHub API"),
    ):
        assert any(value in row and citation in row for row in fields), (value, citation)


def test_natural_language_trial_has_no_completion_claim() -> None:
    trial, = (prose(row) for row in rows(section("run"))
              if "Drishti, the staged package" in row and "the standard instruction" in row)
    assert "we configured the local Ollama model" in trial
    assert "before making a model request" in trial
    assert "no completion time was measured" in trial
    assert "Click the Save button." in prose(section("run"))
