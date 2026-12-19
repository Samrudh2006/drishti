"""The planner: the service the screen and the words go to, and what travels with them.

This is the surface most of the disclosure is about, and the one place the tree's own
notes, lessons and skills are described as leaving: they travel inside the prompt the
planner already receives, which is why they are named here rather than given lines
that would suggest a second destination.
"""

from __future__ import annotations

from drishti.config import Config
from drishti.disclosure import ROLES, on_this_machine, services, text, unclaimed


def test_every_planner_field_has_a_role() -> None:
    assert unclaimed("planner") == []


def test_a_planner_field_that_loses_its_role_fails_here(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import drishti.disclosure as disclosure

    monkeypatch.delitem(disclosure.ROLES, "provider")
    assert disclosure.unclaimed("planner") == ["provider"]


def test_the_planner_receives_the_screen_and_the_words() -> None:
    assert ROLES["provider"] == ("planner", "the screen it is shown, and the words you said")


def test_a_hosted_planner_is_named_as_its_host() -> None:
    config = Config()
    config.provider = "https://api.deepseek.com/v1"
    body = text(config)
    assert "planner -> api.deepseek.com" in body, body
    assert on_this_machine(config.provider) is False


def test_a_local_model_is_this_machine_and_says_so() -> None:
    assert ROLES["local_llm"][0] == "this machine"
    assert "when it answers instead of the planner" in ROLES["local_llm"][1]


def test_the_notes_the_lessons_and_the_skills_travel_inside_the_prompt() -> None:
    """Three fields, one destination: each is said to go in the prompt, not elsewhere."""
    for field in ("app_notes", "lessons", "skills"):
        assert ROLES[field][0] == "planner", field
        assert "in the prompt" in ROLES[field][1], (field, ROLES[field][1])


def test_a_loopback_planner_is_named_as_this_machine() -> None:
    config = Config()
    config.provider = "http://127.0.0.1:1234/v1"
    assert on_this_machine(config.provider) is True
    assert "planner -> this machine" in text(config)


def test_the_services_are_listed_in_the_order_a_person_reads_them() -> None:
    """Planner first, then the safety check, then the rest: the order is the doc's."""
    roles = [service.role for service in services(Config())]
    assert roles[0] == "planner", roles
    assert "safety check" in roles, roles
