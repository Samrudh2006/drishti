"""Asking macOS for the permissions the doctor reports.

The four panes macOS can be asked about used to be reported and never requested, so
the row said MISSING whether nobody had asked or the person had refused. The calls
themselves cannot run here, so the test stands in for the system modules and checks
what we ask for, that one unaskable pane does not stop the rest, and that the doctor
asks before it reports so its MISSING means "still refused".
"""

from __future__ import annotations

import sys
import types
from typing import Any

import pytest

from drishti.act import perm


class FakeSystem:
    """Stand-in for Quartz and ApplicationServices, recording every call."""

    def __init__(self, *, granted: bool = False, fail: set[str] = frozenset()) -> None:
        self.granted = granted
        self.fail = fail
        self.events: list[str] = []

    # -- Quartz ------------------------------------------------------------
    def _request(self, name: str):
        def call() -> bool:
            self.events.append(f"ask:{name}")
            if name in self.fail:
                raise AttributeError(name)
            return self.granted

        return call

    def _preflight(self, name: str):
        def call() -> bool:
            self.events.append(f"preflight:{name}")
            return self.granted

        return call

    # -- ApplicationServices ----------------------------------------------
    kAXTrustedCheckOptionPrompt = "prompt"

    def AXIsProcessTrusted(self) -> bool:
        self.events.append("preflight:Accessibility")
        return self.granted

    def AXIsProcessTrustedWithOptions(self, options: dict[str, Any]) -> bool:
        assert options == {self.kAXTrustedCheckOptionPrompt: True}, "the plain check asks nobody"
        self.events.append("ask:Accessibility")
        return self.granted


@pytest.fixture
def macos(monkeypatch: pytest.MonkeyPatch):
    """Pretend to be macOS, with a system that answers and remembers."""
    fake = FakeSystem()

    def install(**kwargs: Any) -> FakeSystem:
        system = FakeSystem(**kwargs)
        quartz = types.ModuleType("Quartz")
        quartz.CGRequestScreenCaptureAccess = system._request("Screen Recording")
        quartz.CGRequestListenEventAccess = system._request("Input Monitoring")
        quartz.CGRequestPostEventAccess = system._request("Post events")
        quartz.CGPreflightScreenCaptureAccess = system._preflight("Screen Recording")
        quartz.CGPreflightListenEventAccess = system._preflight("Input Monitoring")
        quartz.CGPreflightPostEventAccess = system._preflight("Post events")
        services = types.ModuleType("ApplicationServices")
        services.kAXTrustedCheckOptionPrompt = system.kAXTrustedCheckOptionPrompt
        services.AXIsProcessTrusted = system.AXIsProcessTrusted
        services.AXIsProcessTrustedWithOptions = system.AXIsProcessTrustedWithOptions
        monkeypatch.setitem(sys.modules, "Quartz", quartz)
        monkeypatch.setitem(sys.modules, "ApplicationServices", services)
        monkeypatch.setattr(sys, "platform", "darwin")
        return system

    install.fake = fake  # type: ignore[attr-defined]
    return install


def test_every_pane_the_doctor_reports_is_asked_for(macos) -> None:
    system = macos()
    asked = perm.ask()
    assert asked == list(perm.ASKABLE)
    assert [event for event in system.events if event.startswith("ask:")] == [
        f"ask:{name}" for name in perm.ASKABLE
    ]


def test_a_pane_the_system_cannot_be_asked_about_does_not_stop_the_others(macos) -> None:
    """The listen and post requests are macOS 10.15 and later; an older system has
    them missing, and the preflight still reports those panes."""
    system = macos(fail={"Post events"})
    asked = perm.ask()
    assert "Post events" not in asked
    assert asked == ["Screen Recording", "Input Monitoring", "Accessibility"]
    assert "ask:Accessibility" in system.events


def test_the_doctor_asks_before_it_reports_and_a_refusal_stays_missing(macos) -> None:
    """The row has to survive a declined prompt: that is what makes it worth reading."""
    from drishti import cli

    system = macos(granted=False)
    rows = dict((name, status) for name, status, _why in cli._perm_checks_macos())
    assert rows["Post events"] == "MISSING"
    assert rows["Screen Recording"] == "MISSING"
    assert rows["Accessibility"] == "MISSING"
    asked = [event for event in system.events if event.startswith("ask:")]
    assert asked[:3] == ["ask:Screen Recording", "ask:Input Monitoring", "ask:Post events"], (
        "the doctor reported before it asked, so MISSING could mean nobody asked"
    )


def test_a_granted_pane_is_reported_as_ok_after_asking(macos) -> None:
    from drishti import cli

    macos(granted=True)
    rows = dict((name, status) for name, status, _why in cli._perm_checks_macos())
    assert rows["Post events"] == "ok"
    assert rows["Accessibility"] == "ok"


def test_nothing_is_asked_on_a_platform_that_has_no_panes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    assert perm._bindings() == {}
    assert perm.ask() == []


def test_the_client_asks_on_the_way_in(macos) -> None:
    """Opening the app is where a person meets the panes, not `doctor`."""
    from drishti.client.app import Client

    system = macos()
    Client._ask_permissions(None)
    assert "ask:Post events" in system.events
    assert "ask:Accessibility" in system.events


def test_the_client_asks_nothing_off_macos(monkeypatch: pytest.MonkeyPatch) -> None:
    from drishti.client.app import Client

    asked: list[str] = []
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(perm, "ask", lambda: asked.append("asked") or [])
    Client._ask_permissions(None)
    assert asked == []
