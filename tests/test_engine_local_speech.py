"""Speech models this machine runs itself: where they live, and what is missing.

Nothing here downloads anything. These tests are about the answers a user sees
before a model can run: is this spec one we know, where do its files go, is it
installed, and what exactly is wrong when it cannot run.

The module is named once, so pointing LOCAL at our module runs the same tests.
"""

from __future__ import annotations

import importlib
import os
import sys
from pathlib import Path
from typing import Any

import pytest

LOCAL = os.environ.get("DRISHTI_LOCAL_SPEECH_MODULE", "drishti.audio.local_speech")


def local() -> Any:
    return importlib.import_module(LOCAL)


# ---------------------------------------------------------------- the catalog


def test_the_models_the_product_offers_are_the_ones_it_names() -> None:
    mod = local()
    assert set(mod.MODELS) == {"parakeet:v3", "canary:180m-flash", "whisper:small", "whisper:turbo"}
    assert mod.DEFAULT == "parakeet:v3"
    assert mod.RATE == 16_000
    assert mod.THREADS == 4


def test_a_spec_is_local_only_when_it_is_one_of_them() -> None:
    mod = local()
    assert mod.is_local("parakeet:v3") is True
    assert mod.is_local("whisper:turbo") is True
    assert mod.is_local("whisper") is False
    assert mod.is_local("openai:gpt-4o-mini-transcribe") is False
    assert mod.is_local("") is False


def test_every_model_says_where_its_files_come_from_and_how_big_they_are() -> None:
    mod = local()
    for spec, model in mod.MODELS.items():
        assert model.folder and model.repo and model.revision, spec
        assert model.files, spec
        for saved, (name, size, digest) in model.files.items():
            assert saved and name, spec
            assert size > 0, spec
            assert len(digest) == 64 and digest == digest.lower(), spec


# ------------------------------------------------------------------ the folder


def test_the_models_folder_follows_the_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("DRISHTI_MODELS_DIR", str(tmp_path))
    assert local().models_root() == tmp_path
    assert local().model_dir("parakeet:v3") == tmp_path / local().MODELS["parakeet:v3"].folder


def test_without_the_variable_the_folder_is_drishtis_own(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DRISHTI_MODELS_DIR", raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", "/local/appdata")
    assert local().models_root() == Path("/local/appdata/Drishti/models")

    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    assert local().models_root().name == "models"
    assert local().models_root().parent.name == "Drishti"

    monkeypatch.setattr(sys, "platform", "linux")
    assert local().models_root() == Path.home() / ".drishti" / "models"


def test_no_old_folder_name_is_read_any_more(monkeypatch: pytest.MonkeyPatch) -> None:
    """Nothing has downloaded a Drishti model yet, so the rename orphans nobody
    and there is no legacy path to fall back to."""
    monkeypatch.delenv("DRISHTI_MODELS_DIR", raising=False)
    monkeypatch.setattr(sys, "platform", "linux")
    assert "freefall" not in str(local().models_root()).lower()


def test_another_apps_copies_are_only_looked_for_on_a_mac(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    assert local().other_copies() == []
    monkeypatch.setattr(sys, "platform", "darwin")
    assert local().other_copies(), "Handy keeps the same files on a mac"


# ------------------------------------------------------------- can it run now


@pytest.mark.parametrize(
    ("version", "supported"),
    [((3, 11), False), ((3, 12), True), ((3, 13), True), ((3, 14), False)],
)
def test_the_python_the_extra_has_wheels_for(
    version: tuple[int, int], supported: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "version_info", (*version, 0, "final", 0))
    assert local().python_supported() is supported


def test_an_installed_model_is_installed_when_its_files_are_all_the_right_size(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("DRISHTI_MODELS_DIR", str(tmp_path))
    mod = local()
    spec = "parakeet:v3"
    assert mod.installed(spec) is False
    folder = mod.model_dir(spec)
    folder.mkdir(parents=True)
    for saved, (_, size, _) in mod.MODELS[spec].files.items():
        (folder / saved).write_bytes(b"\0" * size)
    assert mod.installed(spec) is True


def test_a_file_of_the_wrong_size_means_not_installed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("DRISHTI_MODELS_DIR", str(tmp_path))
    mod = local()
    spec = "parakeet:v3"
    folder = mod.model_dir(spec)
    folder.mkdir(parents=True)
    for saved, (_, size, _) in mod.MODELS[spec].files.items():
        (folder / saved).write_bytes(b"\0" * size)
    first = next(iter(mod.MODELS[spec].files))
    (folder / first).write_bytes(b"\0")
    assert mod.installed(spec) is False


def test_what_is_wrong_says_what_to_do_about_it(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("DRISHTI_MODELS_DIR", str(tmp_path))
    mod = local()

    monkeypatch.setattr(mod, "python_supported", lambda: False)
    assert mod.problem("parakeet:v3") == mod.UNSUPPORTED
    assert "Python 3.12 or 3.13" in mod.UNSUPPORTED

    monkeypatch.setattr(mod, "python_supported", lambda: True)
    monkeypatch.setattr(mod, "runtime_available", lambda: False)
    assert mod.problem("parakeet:v3") == mod.NO_RUNTIME
    assert "local-stt extra" in mod.NO_RUNTIME

    monkeypatch.setattr(mod, "runtime_available", lambda: True)
    message = mod.problem("parakeet:v3")
    assert message is not None
    assert message.startswith("The speech model parakeet:v3 is not downloaded.")
    assert "drishti speech-model install parakeet:v3" in message

    folder = mod.model_dir("parakeet:v3")
    folder.mkdir(parents=True)
    for saved, (_, size, _) in mod.MODELS["parakeet:v3"].files.items():
        (folder / saved).write_bytes(b"\0" * size)
    assert mod.problem("parakeet:v3") is None


def test_a_missing_runtime_is_read_from_the_installed_distributions(monkeypatch: pytest.MonkeyPatch) -> None:
    mod = local()
    import importlib.metadata as metadata

    class Dist:
        def __init__(self, installer: str) -> None:
            self.installer = installer

        def read_text(self, name: str) -> str:
            assert name == "INSTALLER"
            return self.installer

    monkeypatch.setattr(metadata, "distribution", lambda name: Dist("pip\n"))
    assert mod.runtime_available() is True

    def missing(name: str) -> Any:
        raise metadata.PackageNotFoundError(name)

    monkeypatch.setattr(metadata, "distribution", missing)
    assert mod.runtime_available() is False


def test_an_interrupted_install_does_not_count_as_installed(monkeypatch: pytest.MonkeyPatch) -> None:
    """pip writes INSTALLER last, so a package with no INSTALLER is half there."""
    mod = local()
    import importlib.metadata as metadata

    class Half:
        def read_text(self, name: str) -> str:
            return ""

    monkeypatch.setattr(metadata, "distribution", lambda name: Half())
    assert mod.runtime_available() is False


# -------------------------------------------------------------- the language


def test_the_language_is_the_first_preferred_one_the_model_knows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DRISHTI_SPEECH_LANGUAGE", "te")
    monkeypatch.setenv("LANG", "en_US.UTF-8")
    assert local().language(("te", "en")) == "te"


def test_a_regional_tag_is_reduced_to_its_language(monkeypatch: pytest.MonkeyPatch) -> None:
    # These two tests are about the LANG fallback, so they run the branch that reads
    # LANG. On darwin the function deliberately asks the Mac for the person's own
    # preferred languages FIRST and only then looks at LANG - a desktop app should
    # follow the system language, not an environment variable - so on a Mac runner
    # this answers "en" and the test fails for being about the wrong branch.
    #
    # Do not "fix" audio/local_speech.py to make this pass: that would make the app
    # ignore the language of the person using it. The platform is patched here
    # because the platform IS the function's input, not to simulate a missing module.
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.delenv("DRISHTI_SPEECH_LANGUAGE", raising=False)
    monkeypatch.setenv("LANG", "pt_BR.UTF-8")
    assert local().language(("pt", "en")) == "pt"


def test_a_model_that_knows_none_of_the_preferences_gets_its_first(monkeypatch: pytest.MonkeyPatch) -> None:
    # Same branch, same reason as above: this is the LANG path, not the Mac's own.
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.delenv("DRISHTI_SPEECH_LANGUAGE", raising=False)
    monkeypatch.setenv("LANG", "fr_FR.UTF-8")
    assert local().language(("en", "es")) == "en"


def test_the_mac_asks_the_system_for_the_persons_language_first(monkeypatch: pytest.MonkeyPatch) -> None:
    """The darwin branch, tested by making it the live one and giving it an answer.

    This is the behaviour the two tests above must not break: on a Mac, the system's
    preferred languages come before LANG. Foundation is faked so the assertion does
    not depend on what this machine's language happens to be.
    """
    import types

    fake = types.ModuleType("Foundation")

    class NSLocale:
        @staticmethod
        def preferredLanguages() -> list[str]:
            return ["pt-BR", "en-US"]

    fake.NSLocale = NSLocale  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "Foundation", fake)
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.delenv("DRISHTI_SPEECH_LANGUAGE", raising=False)
    monkeypatch.setenv("LANG", "en_US.UTF-8")
    assert local().language(("pt", "en")) == "pt"


def test_the_environment_beats_the_locale(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DRISHTI_SPEECH_LANGUAGE", "es-ES")
    monkeypatch.setenv("LANG", "en_US.UTF-8")
    assert local().language(("en", "es")) == "es"


# ------------------------------------------------------------------ the error


def test_a_local_model_that_cannot_run_says_so_in_the_users_words() -> None:
    error = local().LocalSpeechError("the model is missing")
    assert isinstance(error, RuntimeError)
    assert str(error) == "the model is missing"
