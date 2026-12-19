"""The landing script never leaves its own checkout's `origin/main` behind a push it made.

On 20 December `land_main.py` pushed the docs pair and printed `d0501e15..352b0717`, the push
was real, and the local `origin/main` still said `d0501e15` because nothing fetched after it.
Two staged branches were then cut from that stale ref, and the mistake presented as a clean
rebase onto a base missing two commits - a green result that proved nothing.

The property is not "remember to fetch". It is "a push this script made cannot leave the ref
behind it", and it is asserted here so the rule does not depend on the person running it.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "land_main.py"


def land_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("land_main_under_test", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def script(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[ModuleType, list[str]]:
    module = land_module()
    token = tmp_path / "token.txt"
    token.write_text("not-a-real-token", encoding="utf-8")
    calls: list[str] = []

    def fake_fetch() -> None:
        calls.append("fetch")

    def fake_push(command: list[str]) -> int:
        calls.append("push")
        return 0

    monkeypatch.setattr(module, "fetch", fake_fetch)
    monkeypatch.setattr(module, "stale_base", lambda: "")
    monkeypatch.setattr(module, "strangers_being_pushed", list)
    monkeypatch.setattr(module, "ci_on_main", lambda repo, tok: ("completed", "abc1234", 1, "success"))
    monkeypatch.setattr(module.subprocess, "call", fake_push)
    monkeypatch.setattr(module.sys, "argv", ["land_main.py", "--token-file", str(token)])
    return module, calls


def test_a_push_is_followed_by_a_fetch(script: tuple[ModuleType, list[str]]) -> None:
    module, calls = script
    assert module.main(["--token-file", module.sys.argv[-1]]) == 0
    assert calls[-1] == "fetch", f"the ref was left behind the push it made: {calls}"
    assert "push" in calls


def test_a_failed_push_is_not_followed_by_a_fetch(
    script: tuple[ModuleType, list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    module, calls = script

    def failing_push(command: list[str]) -> int:
        calls.append("push")
        return 1

    monkeypatch.setattr(module.subprocess, "call", failing_push)
    assert module.main(["--token-file", module.sys.argv[-1]]) == 1
    assert calls == ["fetch", "push"], f"a failed push must not fetch again: {calls}"
