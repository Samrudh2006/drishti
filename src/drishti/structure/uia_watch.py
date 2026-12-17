"""A window's element list, rebuilt when the window says it changed.

Reading a window costs a walk; polling it costs a walk nobody asked for. So the
window is asked to say when it changes instead: focus moving to another control
and the structure of the subtree changing are the two events that can make a
cached element list wrong, and both are cheap to subscribe to.

The rule this module keeps is the one that matters for a click: a read must not
serve a tree from before the window moved. Every event marks the cache dirty and
the next read rebuilds; a read while nothing has happened returns the list it
already has.

What is ours and what is not: the invalidation rule, the subscription lifecycle
and the retry after a failed read are here and are tested with a fake watcher on
any OS. The three UIA calls that subscribe and unsubscribe are wrapped in
`UiaEvents`, which is written but unexecuted on the build box, the same way the
capture rung's binding is.
"""

from __future__ import annotations

from typing import Any, Callable, Protocol

from .elements import Element
from .uia_win import UiaReader, UiaUnavailable

Handler = Callable[[Any], None]


class Watcher(Protocol):
    """What a cache needs from UI Automation: subscribe, and take it back."""

    def watch(self, window: Any, on_event: Handler) -> Any:
        """Subscribe to focus and structure changes for `window`; return a handle."""

    def unwatch(self, handle: Any) -> None:
        """Stop watching, whatever the handle came from."""


class UiaEvents:
    """The real watcher: two UIA event subscriptions and their removal.

    Focus changes are process-wide in UIA and structure changes are scoped to the
    element that was handed in, so both are registered against the same window and
    removed together. Unexecuted on the build box: what it proves is that the
    calls are made with the right arguments and that removal happens once per
    subscription, which the fake client in the tests checks.
    """

    def __init__(self, auto: Any = None) -> None:
        self._auto = auto
        self._subscribed: list[tuple[str, Any]] = []

    def _client(self) -> Any:
        if self._auto is None:
            raise UiaUnavailable("no UI Automation client to watch with")
        return self._auto

    def watch(self, window: Any, on_event: Handler) -> list[tuple[str, Any]]:
        auto = self._client()
        handles: list[tuple[str, Any]] = []
        focus = getattr(auto, "AddFocusChangedEventHandler", None)
        if focus is not None:
            handle = focus(on_event)
            handles.append(("focus", handle))
        structure = getattr(auto, "AddStructureChangedEventHandler", None)
        if structure is not None:
            handle = structure(on_event, 1, window)  # TreeScope_Subtree, this window
            handles.append(("structure", handle))
        if not handles:
            raise UiaUnavailable("this UI Automation client cannot watch events")
        self._subscribed.extend(handles)
        return handles

    def unwatch(self, handle: Any) -> None:
        auto = self._auto
        if auto is None:
            return
        for kind, value in handle if isinstance(handle, list) else []:
            remove = getattr(auto, "RemoveFocusChangedEventHandler" if kind == "focus" else "RemoveStructureChangedEventHandler", None)
            if remove is not None:
                try:
                    remove(value)
                except Exception:
                    pass
        self._subscribed = [pair for pair in self._subscribed if pair not in (handle or [])]


class ElementCache:
    """One window's elements, kept until the window says it moved."""

    def __init__(self, reader: UiaReader, watcher: Watcher | None = None) -> None:
        self._reader = reader
        self._watcher = watcher
        self._window: Any = None
        self._handle: Any = None
        self._elements: list[Element] | None = None
        self._dirty = True
        self.rebuilds = 0
        self.hits = 0

    # -- lifecycle ---------------------------------------------------------

    def attach(self, window: Any) -> bool:
        """Start watching a window. False when there is nothing to watch.

        A cache with no window subscribes to nothing: an unbound event handler
        would be woken by every window on the desktop and invalidate a list that
        belongs to none of them.
        """
        self.close()
        self._window = window
        self._dirty = True
        if window is None or self._watcher is None:
            return False
        try:
            self._handle = self._watcher.watch(window, self._changed)
        except Exception:
            self._handle = None
            return False
        return True

    def close(self) -> None:
        """Stop watching. The list stays as it is; the next attach starts over."""
        handle, self._handle = self._handle, None
        if handle is not None and self._watcher is not None:
            try:
                self._watcher.unwatch(handle)
            except Exception:
                pass

    @property
    def subscribed(self) -> bool:
        return self._handle is not None

    @property
    def dirty(self) -> bool:
        return self._dirty

    # -- the read ----------------------------------------------------------

    def _changed(self, _event: Any = None) -> None:
        """An event arrived: the list is not to be trusted until it is rebuilt."""
        self._dirty = True

    def elements(self) -> list[Element]:
        """The window's elements: the cached list when it is fresh, else a rebuild.

        A rebuild that fails leaves the cache dirty rather than handing back the
        old list: the old list is exactly what the event said was wrong.
        """
        if self._elements is not None and not self._dirty:
            self.hits += 1
            return self._elements
        found = self._reader.read(self._window)
        self._elements = found
        self._dirty = False
        self.rebuilds += 1
        return found

    def invalidate(self) -> None:
        """Mark the list stale, for a caller that knows better than the events."""
        self._dirty = True
