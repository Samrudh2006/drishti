"""The pointer lane's refusals: an unknown lane, a missing URL, cleartext off-box.

This lane sends screen frames to another process, so the address rules are the
privacy boundary and are asserted as behaviour.
"""

from __future__ import annotations

import pytest

from drishti.config import Config
from drishti.engine.point import PointerError, get_pointer, guard_for, pointer_url


def cfg(**kwargs: object) -> Config:
    base = Config()
    for key, value in kwargs.items():
        setattr(base, key, value)
    return base


def test_the_lane_is_off_unless_it_is_asked_for() -> None:
    assert get_pointer("", cfg()) is None
    assert get_pointer("none", cfg()) is None
    assert get_pointer("off", cfg()) is None


def test_a_lane_nobody_serves_is_refused_and_names_the_one_that_exists() -> None:
    with pytest.raises(PointerError) as caught:
        pointer_url("yolo:x", cfg())
    assert "unknown pointer" in str(caught.value)
    assert "dexter" in str(caught.value)


def test_dexter_without_an_address_says_which_variable_sets_it() -> None:
    with pytest.raises(PointerError) as caught:
        pointer_url("dexter", cfg(dexter_url=""))
    assert "DRISHTI_DEXTER_URL" in str(caught.value)


def test_a_loopback_address_is_allowed() -> None:
    assert pointer_url("dexter", cfg(dexter_url="ws://127.0.0.1:8770/ws")) == "ws://127.0.0.1:8770/ws"


def test_a_remote_cleartext_address_is_refused_unless_it_is_allowed() -> None:
    with pytest.raises(PointerError) as caught:
        pointer_url("dexter", cfg(dexter_url="ws://10.0.0.5:8770/ws"))
    assert "unencrypted" in str(caught.value)
    allowed = cfg(dexter_url="ws://10.0.0.5:8770/ws", dexter_allow_cleartext=True)
    assert pointer_url("dexter", allowed) == "ws://10.0.0.5:8770/ws"


def test_the_privacy_guard_is_absent_until_a_box_is_given_and_refuses_a_bad_one() -> None:
    assert guard_for(cfg(pointer_guard_box="")) is None
    with pytest.raises(PointerError) as caught:
        guard_for(cfg(pointer_guard_box="not a box"))
    assert "x0,y0,x1,y1" in str(caught.value)
    assert callable(guard_for(cfg(pointer_guard_box="0,0,100,100")))
