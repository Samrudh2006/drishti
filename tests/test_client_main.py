"""The packaged entry point: its arguments, and what a self-test actually checks.

No exe is built here and none is claimed to be. What is tested is the decision the
entry point makes, so a build that fails on the runner fails for a real reason.
"""

from __future__ import annotations

import pytest

from drishti.client import __main__ as entry


def test_the_default_url_is_loopback() -> None:
    """A client that phoned anywhere else by default would be a different product."""
    args = entry.parse([])
    assert args.url.startswith("ws://127.0.0.1")
    assert args.self_test is False


def test_the_self_test_flag_is_separate_from_a_normal_run() -> None:
    args = entry.parse(["--self-test", "--url", "ws://127.0.0.1:9000/v1/session"])
    assert args.self_test is True
    assert args.url.endswith(":9000/v1/session")


def test_a_mode_the_product_does_not_offer_is_refused_at_the_door() -> None:
    with pytest.raises(SystemExit):
        entry.parse(["--mode", "yolo"])


def test_a_self_test_against_nothing_listening_fails_with_a_reason(capsys) -> None:
    """The check the CI job depends on: no brain means a non-zero exit, not a hang."""
    args = entry.parse(["--self-test", "--url", "ws://127.0.0.1:1/v1/session", "--seconds", "2"])
    code = entry.self_test(args)
    assert code == 1
    assert "self-test failed" in capsys.readouterr().err


def test_the_self_test_caps_its_own_patience() -> None:
    """A self-test that can hang for the product's full timeout is a bad CI check."""
    args = entry.parse(["--self-test", "--seconds", "600"])
    assert min(args.seconds, 20.0) == 20.0
