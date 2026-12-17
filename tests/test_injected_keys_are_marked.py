"""Our own injected keys carry the mark the input hook reads.

The hook has two ways to recognise an injection: our tag in `dwExtraInfo`, which is
precise, and Windows' LLKHF_INJECTED flag, which every macro tool, every on-screen
keyboard and every Remote Desktop session also sets. Only the tag can tell the
agent's keys from the person's, and nothing in the product was setting it: the
protection the hook's docstring promised did not exist.
"""

from __future__ import annotations

from drishti._win32 import OUR_TAG


def test_the_clients_key_and_mouse_records_are_marked() -> None:
    from drishti.client import win_input

    key = win_input._key(vk=0x41)
    assert int(key.union.ki.dwExtraInfo or 0) == OUR_TAG, "the client's typed key is not marked as ours"
    up = win_input._key(vk=0x41, flags=win_input.KEYEVENTF_KEYUP)
    assert int(up.union.ki.dwExtraInfo or 0) == OUR_TAG
    click = win_input._mouse(win_input.MOUSEEVENTF_LEFTDOWN)
    assert int(click.union.mi.dwExtraInfo or 0) == OUR_TAG, "the client's click is not marked as ours"


def test_the_brains_key_records_are_marked() -> None:
    from drishti.actor import key_record

    record = key_record(vk=0x0D)
    assert int(record.u.ki.dwExtraInfo) == OUR_TAG, "a key the brain types is not marked as ours"
    unicode_record = key_record(scan=0x41, flags=0x0004)  # KEYEVENTF_UNICODE
    assert int(unicode_record.u.ki.dwExtraInfo) == OUR_TAG
