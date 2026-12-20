"""The desktop belongs to one thread, and the loop that serves the session never waits on it.

Two things are true of this client at the same time, and the first two attempts each fixed
one and broke the other.

**The socket has to be answered while a line is being carried out.** The session keeps
itself alive with a ping the other end must answer inside its keepalive window. A line
takes as long as the desktop takes - a focus, `SendInput`, then a poll until the window
holds the text, and for an `open` a wait for the window to appear - and a loop sitting
inside that call answers nothing. Miss the window and the connection closes mid-line
(`1011 keepalive ping timeout`), the brain never receives the acknowledgement, and a line
that was half done is lost.

**The desktop calls belong to the thread the desktop has always been driven from.** The
first attempt moved `actor.run` onto a `ThreadPoolExecutor` (`3c3ef4e`): the loop stayed
free and the packaged client could no longer drive the desktop, and it was reverted. The
second attempt kept the loop free on a dedicated thread that initialised COM as a
single-threaded apartment before building the actor on it: the packaged client opened
Notepad and the reply never came back to the loop - `ended 'time (a command was still in
flight)'; 0 command(s)`. A thread with an apartment is not the same as the thread that
owns the desktop, and only the packaged build could tell the two apart.

So the roles are the other way round. **The main thread keeps the desktop**, exactly
where every version that worked drove it from, and the asyncio loop runs on a worker
thread of its own:

* the entry point calls `served_here()` on the main thread before anything builds an
  actor, so `desktop_actor()` builds it there, in the thread that will use it;
* the loop starts on a worker thread, and the main thread then runs `serve_here()`: it
  takes desktop calls off the queue and carries them out until the session ends;
* the loop awaits those calls and is never inside one, so the socket is answered, the
  keepalive included.

One thread and not a pool: a desktop takes one line at a time, and two threads driving
one desktop race for the focus.
"""

from __future__ import annotations

import asyncio
import queue
import sys
import threading
from concurrent.futures import Future
from typing import Any, Callable, TypeVar

T = TypeVar("T")

# COINIT_APARTMENTTHREADED is the single-threaded apartment UI Automation, the clipboard
# and the shell all expect. OLE1DDE is dropped because nothing here drags and drops.
COINIT_APARTMENTTHREADED = 0x2
COINIT_DISABLE_OLE1DDE = 0x4

S_OK = 0
S_FALSE = 1


class DesktopStopped(RuntimeError):
    """The desktop thread is not running, so a call on it cannot be carried out."""


_OLE32: Any = None


def _load_ole32() -> Any:
    """Load `ole32` once, on whichever thread gets here first, and remember the handle.

    This is deliberately not inside `initialise_com`. Loading a `CDLL` is first-time work:
    it imports `ctypes` and builds the library object, and doing that on a thread we have
    just started put a garbage collection inside `ctypes/__init__.py` on the worker, which
    on Windows 3.11/3.12 is `0x80000003` and takes the process with it - three runs on
    19 December died that way, at `desktop.py:75`. Loading it at import time, on the main
    thread and before any worker exists, means the worker never enters `CDLL.__init__`.
    """
    global _OLE32
    if sys.platform != "win32":
        return None
    if _OLE32 is None:
        import ctypes

        ole32 = ctypes.WinDLL("ole32")
        ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        ole32.CoInitializeEx.restype = ctypes.c_long
        _OLE32 = ole32
    return _OLE32


def initialise_com() -> int:
    """Give this thread a single-threaded apartment, and say what Windows answered.

    `S_OK` is a fresh apartment, `S_FALSE` is one this thread already had - both are
    fine. Anything negative is a refusal and is reported rather than raised: a client
    that cannot have an apartment is still a client, and the caller can say what went
    wrong instead of dying inside a thread nobody is watching.

    The library itself was loaded on the main thread at import; only the apartment call
    happens here, because that call is the one that has to be made by the thread that
    wants it.
    """
    if sys.platform != "win32":
        return S_OK
    try:
        ole32 = _load_ole32()
        return int(ole32.CoInitializeEx(None, COINIT_APARTMENTTHREADED | COINIT_DISABLE_OLE1DDE))
    except Exception:
        return -1


if sys.platform == "win32":
    # On the main thread, at import, before the loop thread and the desktop thread exist.
    # A failure here is not raised: a client with no apartment is still a client, and
    # `initialise_com` reports the refusal where a person can see it.
    try:
        _load_ole32()
    except Exception:  # noqa: S110 - reported by initialise_com, not fatal at import
        pass


def close_com() -> None:
    """Close the apartment this thread opened. Paired with one successful initialise.

    The handle is the warmed one, never a new one. This used to build a fresh `CDLL` of
    ole32 here, on the thread that was leaving: a late `ctypes` import and `CDLL.__init__`
    in a `finally` block, allocating while other threads were allocating, which is the
    same shape `_load_ole32` exists to remove from `initialise_com` and the shape of the
    `0x80000003` abort this module has died on. The pair was fixed on the opening side and
    left on the closing side; this is the closing side.

    Nothing is loaded when nothing was opened: no apartment came through this module, so
    there is no apartment to close, and a load here would be first-time work on a thread
    that is on its way out.
    """
    if sys.platform != "win32":
        return
    ole32 = _OLE32
    if ole32 is None:
        return
    try:
        ole32.CoUninitialize()
    except Exception:
        pass


class DesktopThread:
    """The one thread that drives the desktop: it builds the actor and runs every call.

    Two ways to own it, and the product uses the first:

    * `served_here()` claims the calling thread - the main thread - and `serve_here()`
      then carries calls out on it. This is the arrangement that keeps the actor on the
      thread every packaged build that worked drove it from.
    * `start()` spawns a thread that owns it. Nothing in the product uses this; it is
      what a test or a script gets when it asks for a desktop call without claiming one.

    Either way, a call made from the owning thread runs where it stands (so a callback
    from inside the actor cannot deadlock on itself) and a call from any other thread is
    queued and awaited, which is what keeps the loop out of the desktop.
    """

    def __init__(
        self,
        *,
        name: str = "drishti-desktop",
        com: Callable[[], int] | None = None,
        uncom: Callable[[], None] | None = None,
    ) -> None:
        self.name = name
        self._com = com if com is not None else initialise_com
        self._uncom = uncom if uncom is not None else close_com
        self._queue: queue.Queue[Any] = queue.Queue()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._owner: int | None = None
        self._claimed = False
        self._stopped = False
        self._serving = False
        # What the apartment call answered on the thread, and which thread that was.
        # None until the thread has started, so "not started" and "started, refused"
        # are different answers rather than both reading as zero.
        self.com: int | None = None
        self.ident: int | None = None

    # -- lifecycle ----------------------------------------------------------

    def served_here(self) -> None:
        """Own the desktop on the calling thread, and give it an apartment now.

        Called by the entry point on the main thread before anything builds an actor, so
        the actor is built here and every call to it is carried out here. `serve_here()`
        is what then runs those calls.
        """
        with self._lock:
            if self._claimed and self._owner == threading.get_ident():
                return
            self._claimed = True
            self._stopped = False
            self._owner = threading.get_ident()
            self.ident = self._owner
        self._open_apartment()

    def serve_here(self, poll: float = 0.05) -> None:
        """Carry out queued desktop calls on the calling thread, until `stop()`.

        The main thread's whole job while a session runs. Each call is carried out on
        this thread and its result handed back to whoever queued it; between calls this
        waits briefly, so an idle desktop costs nothing.
        """
        with self._lock:
            if not self._claimed or self._owner != threading.get_ident():
                raise RuntimeError("serve_here() must run on the thread that called served_here()")
            self._serving = True
        try:
            while True:
                if self._stopped:
                    return
                try:
                    item = self._queue.get(timeout=poll)
                except queue.Empty:
                    continue
                if item is None:
                    return
                self._carry_out(item)
        finally:
            with self._lock:
                self._serving = False
            self._refuse_the_rest()
            self._close_apartment()

    def start(self) -> None:
        """Spawn the owning thread, if nobody has claimed the desktop and it is not up."""
        with self._lock:
            if self._claimed:
                return
            self._stopped = False
            if self._thread is not None and self._thread.is_alive():
                return
            self._thread = threading.Thread(target=self._serve, name=self.name, daemon=True)
            self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        """End the desktop: refuse what is queued and let `serve_here()` return."""
        thread = self._thread
        with self._lock:
            self._stopped = True
        self._queue.put(None)
        if thread is not None:
            thread.join(timeout)
            with self._lock:
                if not thread.is_alive():
                    self._thread = None

    @property
    def running(self) -> bool:
        if self._claimed:
            return self._serving and not self._stopped
        thread = self._thread
        return thread is not None and thread.is_alive()

    # -- the two ways to run a call ----------------------------------------

    def _serve(self) -> None:
        self.ident = threading.get_ident()
        self._open_apartment()
        try:
            while True:
                item = self._queue.get()
                if item is None:
                    return
                self._carry_out(item)
        finally:
            self._refuse_the_rest()
            self._close_apartment()

    def _carry_out(self, item: tuple[Callable[..., Any], tuple[Any, ...], Future[Any]]) -> None:
        """Run one queued call and hand its result, or its refusal, to the caller."""
        work, args, future = item
        if not future.set_running_or_notify_cancel():
            return
        try:
            future.set_result(work(*args))
        except BaseException as exc:  # a refusal is the caller's to read, not a dead thread
            future.set_exception(exc)

    def _open_apartment(self) -> None:
        try:
            self.com = int(self._com())
        except Exception:
            self.com = -1

    def _close_apartment(self) -> None:
        if self.com is not None and self.com >= 0:
            try:
                self._uncom()
            except Exception:
                pass
            self.com = None

    def _refuse_the_rest(self) -> None:
        """Nothing queued behind a stopped desktop is carried out, and nobody waits for it."""
        while True:
            try:
                item = self._queue.get_nowait()
            except queue.Empty:
                return
            if item is None:
                continue
            _work, _args, future = item
            if not future.done():
                future.set_exception(DesktopStopped("the desktop stopped before this call ran"))

    # -- the work -----------------------------------------------------------

    def submit(self, work: Callable[..., T], *args: Any) -> Future[T]:
        """Hand a call to the desktop thread and answer a future for its result."""
        if self._on_this_thread():
            done: Future[T] = Future()
            try:
                done.set_result(work(*args))
            except BaseException as exc:
                done.set_exception(exc)
            return done
        if self._stopped:
            stopped: Future[T] = Future()
            stopped.set_exception(DesktopStopped("the desktop has been stopped"))
            return stopped
        self.start()
        future: Future[T] = Future()
        self._queue.put((work, args, future))
        return future

    def call(self, work: Callable[..., T], *args: Any, timeout: float | None = None) -> T:
        """Run a call on the desktop thread and wait for it here."""
        return self.submit(work, *args).result(timeout)

    async def acall(self, work: Callable[..., T], *args: Any) -> T:
        """Run a call on the desktop thread and await it, leaving the loop free."""
        return await asyncio.wrap_future(self.submit(work, *args))

    def build(self, factory: Callable[..., T], *args: Any) -> T:
        """Build the thing that drives the desktop, on the desktop thread.

        The actor has to be made where it will be used: it holds the handles and
        accessibility objects of the thread that made it, and a client that builds them
        here and drives them there is the shape this module exists to remove.
        """
        return self.call(factory, *args)

    def _on_this_thread(self) -> bool:
        if self._owner is not None:
            return threading.get_ident() == self._owner
        return self._thread is not None and threading.get_ident() == self.ident


_DESKTOP: DesktopThread | None = None
_LOCK = threading.Lock()


def desktop() -> DesktopThread:
    """The process's desktop: claimed by the main thread, or spawned on first call.

    It is not started here on purpose. An entry point claims it with `served_here()`
    before anything builds an actor, and anything else starts it by making a call.
    """
    global _DESKTOP
    with _LOCK:
        if _DESKTOP is None:
            _DESKTOP = DesktopThread()
        return _DESKTOP


def reset() -> None:
    """Forget the process's desktop - unless it is still running, in which case keep it.

    This used to stop the thread and clear the object every time, so a suite that resets
    between tests started and tore down one desktop thread per test. Each of those is a
    thread bootstrap and a thread teardown, and every stack we have of the Windows
    `0x80000003` abort is a garbage collection inside exactly that - a thread entering or
    leaving. One worker for the process, started once, is the only change that reduces all
    of them at the same time.

    A desktop that has stopped is still thrown away: the next call starts a fresh one, which
    is what a caller of `reset()` after a stop needs.
    """
    global _DESKTOP
    with _LOCK:
        if _DESKTOP is not None and _DESKTOP.running:
            return
        if _DESKTOP is not None:
            _DESKTOP.stop()
        _DESKTOP = None


async def on_the_desktop(work: Callable[..., T], *args: Any) -> T:
    """Carry out a desktop call off the loop, on the one thread that owns the desktop."""
    return await desktop().acall(work, *args)


def on_the_desktop_now(work: Callable[..., T], *args: Any) -> T:
    """The same, for a caller that is not a loop and can wait here."""
    return desktop().call(work, *args)
