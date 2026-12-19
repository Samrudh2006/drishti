"""The demo: a first minute that shows the thing working, not a page saying it cannot.

The upstream app's onboarding runs a dry run with no model, no key and no permission, so a
stranger sees the pipeline work before configuring anything. Ours said "nothing can run
yet", which is honest and is the worst possible first minute.

So there is a demo: a scripted model, no key, no network, offered before the key box and
before the Ollama download. What it must never become is a pretend model - its name says
"demo" in every line the run prints, its label says scripted, and it runs a dry run, so
nothing is clicked. The honest claim is "the pipeline works"; the dishonest one would be
"the model thought about your screen".
"""

from __future__ import annotations

from pathlib import Path

import pytest

from drishti import config as config_module
from drishti.client import setup
from drishti.engine.provider import VENDORS, get_provider
from drishti.engine.provider.fake import DEMO_LABEL, DEMO_SPEC


@pytest.fixture(autouse=True)
def state_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("DRISHTI_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("DRISHTI_HOME", str(tmp_path / "config"))
    return tmp_path


def test_the_demo_is_a_spec_the_tree_can_build() -> None:
    assert VENDORS["demo"] == "fake"
    provider = get_provider(DEMO_SPEC, config_module.Config())
    assert provider.name.startswith("demo:"), provider.name


def test_the_demo_says_what_it_is_everywhere_a_person_reads_it() -> None:
    assert "scripted" in DEMO_LABEL
    assert "No key" in DEMO_LABEL and "no network" in DEMO_LABEL
    provider = get_provider(DEMO_SPEC, config_module.Config())
    assert "demo" in provider.name


def test_a_config_with_the_demo_is_ready_and_labelled() -> None:
    cfg = config_module.Config()
    cfg.demo = True
    found = setup.detect(cfg, probe=lambda spec, c: None)
    assert found.ready is True
    assert found.kind == "demo"
    assert "scripted" in found.label
    assert "nothing is clicked" in found.detail


def test_the_demo_is_off_unless_a_person_turns_it_on() -> None:
    assert config_module.Config().demo is False
    found = setup.detect(config_module.Config(), probe=lambda spec, c: None)
    assert found.kind != "demo"


def test_saving_the_demo_writes_one_line_and_keeps_the_rest(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text('local_llm = "ollama:qwen3-vl:2b"\n[ollama]\nthink = true\n', encoding="utf-8")
    saved = setup.save_demo(path)
    text = saved.read_text(encoding="utf-8")
    assert text.startswith("demo = true\n"), text
    assert 'local_llm = "ollama:qwen3-vl:2b"' in text, "saving the demo dropped the model line"
    assert "[ollama]" in text


def test_saving_the_demo_twice_does_not_duplicate_the_line(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    setup.save_demo(path)
    setup.save_demo(path)
    assert path.read_text(encoding="utf-8").count("demo = true") == 1


def test_a_config_that_does_not_parse_is_left_alone(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    broken = 'demo = true\n[provider\n'
    path.write_text(broken, encoding="utf-8")
    with pytest.raises(ValueError):
        setup.save_demo(path)
    assert path.read_text(encoding="utf-8") == broken


def test_the_page_offers_the_demo_before_the_key_and_the_download() -> None:
    page = setup.PAGE
    demo = page.index("Try it now, with the demo")
    assert demo < page.index("Download the model"), "the download is offered before the demo"
    assert demo < page.index("Use this key"), "the key box is offered before the demo"


def test_the_demo_is_offered_even_when_a_model_is_ready() -> None:
    """It is the answer to 'does this work', which is a question a person has anyway."""
    cfg = config_module.Config()
    cfg.key_envs = {"openrouter": ["DRISHTI_DEMO_TEST_KEY"]}
    import os

    os.environ["DRISHTI_DEMO_TEST_KEY"] = "sk-or-x"
    try:
        found = setup.detect(cfg, probe=lambda spec, c: None)
        assert found.kind == "key"
        assert "Try it now, with the demo" in setup.PAGE
    finally:
        os.environ.pop("DRISHTI_DEMO_TEST_KEY", None)
