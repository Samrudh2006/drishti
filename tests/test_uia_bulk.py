"""The bulk read: one cache request instead of a property call per element.

What a fake proves here is the decision and the plumbing - that a cache request
is asked for when the client has one, that the cached properties are the ones
read when it succeeds, that a client without the support still reads live, and
that a window which stops answering is given up on rather than waited for. What
it cannot prove is what the real UIA client does with the same calls.
"""

from __future__ import annotations

import time
from typing import Any

import pytest

from drishti.structure import uia_win
from drishti.structure.uia_win import UiaReader, UiaTimeout


@pytest.fixture(autouse=True)
def a_reader_is_closed_when_the_test_ends(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Every reader this test made is closed at the end of it.

    The reader owns a worker thread, and a worker with nothing left to do waits on its
    queue for ever - the leak `docs/known-faults.md` recorded against this file. Closing
    is what the product does when it is finished with the screen, so the test does it
    too, and the suite's thread audit has nothing to report.
    """
    made: list[UiaReader] = []
    original = uia_win.UiaReader.__init__

    def init(self: UiaReader, *args: Any, **kwargs: Any) -> None:
        original(self, *args, **kwargs)
        made.append(self)

    monkeypatch.setattr(uia_win.UiaReader, "__init__", init)
    yield
    for reader in made:
        reader.close()


class Rect:
    def __init__(self, left: int, top: int, right: int, bottom: int) -> None:
        self.left, self.top, self.right, self.bottom = left, top, right, bottom


class CachedControl:
    """A control that answers from a cache, with live answers that differ.

    The live name says "live" and the cached name says "cached", so a read that
    quietly went live cannot pass for one that used the cache.
    """

    def __init__(self, name: str = "cached", children: tuple[Any, ...] = (), *, slow: float = 0.0) -> None:
        self.CachedControlTypeName = "ButtonControl"
        self.CachedName = name
        self.CachedAutomationId = "id-" + name
        self.CachedIsEnabled = True
        self.CachedIsOffscreen = False
        self.CachedBoundingRectangle = Rect(0, 0, 40, 20)
        self.ControlTypeName = "EditControl"
        self.Name = "live"
        # Not the same string as the name: a control whose Name property is identical to its
        # AutomationId loses the name, because that is the id read back rather than a word.
        # This fixture is about which property the read came from, not about naming.
        self.AutomationId = "id-live"
        self.IsEnabled = False
        self.IsOffscreen = False
        self.BoundingRectangle = Rect(0, 0, 99, 99)
        self._children = list(children)
        self._slow = slow
        self.live_children_asked = 0

    def GetCachedChildren(self) -> list[Any]:
        return list(self._children)

    def GetChildren(self) -> list[Any]:
        self.live_children_asked += 1
        if self._slow:
            time.sleep(self._slow)
        return list(self._children)

    def GetValuePattern(self) -> Any:
        raise RuntimeError("no value pattern")


class Window(CachedControl):
    NativeWindowHandle = 4242


class CacheRequest:
    def __init__(self) -> None:
        self.added: list[str] = []

    def AddName(self) -> None:
        self.added.append("Name")

    def AddControlTypeName(self) -> None:
        self.added.append("ControlTypeName")

    def AddBoundingRectangle(self) -> None:
        self.added.append("BoundingRectangle")


class Client:
    """Just enough of the UIA client: a window, a cache request, a cached root."""

    def __init__(self, root: Window) -> None:
        self.root = root
        self.requests: list[CacheRequest] = []
        self.built: list[tuple[int, CacheRequest]] = []

    def CreateCacheRequest(self) -> CacheRequest:
        request = CacheRequest()
        self.requests.append(request)
        return request

    def ElementFromHandleBuildCache(self, hwnd: int, request: CacheRequest) -> Window:
        self.built.append((hwnd, request))
        return self.root

    def GetRootControl(self) -> Any:
        return self.root


def test_the_cache_request_is_asked_for_and_the_cached_properties_are_read() -> None:
    child = CachedControl("Save")
    root = Window("main", children=(child,))
    client = Client(root)
    reader = UiaReader(client, cache=True)

    elements = reader.read(root)

    assert reader.cached_read is True
    assert client.requests and client.built == [(4242, client.requests[0])]
    assert set(client.requests[0].added) >= {"Name", "ControlTypeName", "BoundingRectangle"}
    assert [e.name for e in elements] == ["main", "Save"]
    assert {e.role for e in elements} == {"button"}, "the cached control type is the one read"
    assert all(e.enabled for e in elements), "the cached enabled flag is the one read"
    assert elements[0].rect is not None and elements[0].rect.width == 40
    assert child.live_children_asked == 0, "the walk must not fall back to live children"


def test_a_client_without_caching_still_reads_live() -> None:
    class Plain:
        def GetRootControl(self) -> Any:
            return None

    root = Window("main", children=(CachedControl("Save"),))
    reader = UiaReader(Plain(), cache=True)
    elements = reader.read(root)
    assert reader.cached_read is False
    assert [e.name for e in elements] == ["live", "live"], "without a cache the live values are the truth"
    assert elements[0].enabled is False


def test_a_cache_request_that_fails_falls_back_to_the_live_walk() -> None:
    class Broken(Client):
        def ElementFromHandleBuildCache(self, hwnd: int, request: CacheRequest) -> Window:
            raise RuntimeError("the provider refused a cache request")

    root = Window("main", children=(CachedControl("Save"),))
    reader = UiaReader(Broken(root), cache=True)
    elements = reader.read(root)
    assert reader.cached_read is False
    assert reader.errors == 1
    assert len(elements) == 2, "the live walk still produced the tree"


def test_cache_can_be_turned_off() -> None:
    root = Window("main", children=(CachedControl("Save"),))
    client = Client(root)
    reader = UiaReader(client, cache=False)
    reader.read(root)
    assert client.requests == []
    assert reader.cached_read is False


def test_a_window_that_stops_answering_is_given_up_on() -> None:
    slow = Window("main", children=(CachedControl("Save", slow=0.5),), slow=0.5)
    reader = UiaReader(None, cache=False, timeout_s=0.05)
    started = time.monotonic()
    with pytest.raises(UiaTimeout) as caught:
        reader.read(slow)
    assert time.monotonic() - started < 0.4, "the caller waited for the window"
    assert "0.05s" in str(caught.value)
    assert reader.timed_out is True


def test_no_timeout_means_no_thread_and_no_change() -> None:
    root = Window("main", children=(CachedControl("Save"),))
    reader = UiaReader(None, cache=False)
    assert [e.name for e in reader.read(root)] == ["live", "live"]
    assert reader.timed_out is False


def test_the_budget_is_checked_between_elements() -> None:
    """A tree that is merely large still stops on the deadline, not on the clock
    of the caller's patience."""
    children = tuple(CachedControl(f"b{i}", slow=0.02) for i in range(40))
    root = Window("main", children=children, slow=0.02)
    reader = UiaReader(None, cache=False, timeout_s=0.5)
    with pytest.raises(UiaTimeout):
        reader.read(root)


def test_the_pinned_client_publishes_no_cache_api_so_the_read_is_live() -> None:
    """`cache=True` is a live read on the client we ship against, and that is the fact.

    `CacheRequest` appears zero times in `uiautomation==2.0.29`, and `CachedName` /
    `GetCachedChildren` exist there only as commented-out names. So `_cached_root` returns
    None on the real client and the walk happens live. A test that proved the cache path
    against a fake proved an API the client does not have; this pins what the reader
    actually does, which is the coverage that was missing.
    """
    uiautomation = pytest.importorskip("uiautomation")

    assert not hasattr(uiautomation, "CreateCacheRequest"), "the pinned client grew a cache API; re-read _cached_root"
    assert not hasattr(uiautomation, "ElementFromHandleBuildCache")
