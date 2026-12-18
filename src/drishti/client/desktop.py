"""One thread owns the desktop, and the loop that serves the session never waits on it.

Two things are true of this client at the same time, and they pull against each other.

**The socket has to be answered while a line is being carried out.** The session keeps
itself alive with a ping the other end must answer inside its keepalive window. A line
takes as long as the desktop takes - a focus, `SendInput`, then a poll until the window
holds the text, and for an `open` a wait for the window to appear - and a loop sitting
inside that call answers nothing. Miss the window and the connection closes mid-line
(`1011 keepalive ping timeout`), the brain never receives the acknowledgement, and a
line that was half done is lost. That is the defect that made the packaged client type
one character of a seventy-eight character line.

**The desktop calls belong to one thread.** Windows gives a thread a COM apartment the
first time it asks for one, and an apartment's objects answer only on the thread that
owns them. A worker from a pool is not that thread: `3c3ef4e` moved the actor's `run`
onto a `ThreadPoolExecutor`, which did keep the loop free, and the packaged client could
no longer drive the desktop. It was reverted, so the keepalive defect came back with it.

So there is one thread, for the whole process. It initialises COM as a single-threaded
apartment before anything else happens on it, the actor is *built* on it, and every
desktop call is handed to it and awaited without blocking the loop. One thread and not
a pool, because a desktop takes one line at a time and two threads driving one desktop
race for the focus.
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


def initialise_com() -> int:
    """Give this thread a single-threaded apartment, and say what Windows answered.

    `S_OK` is a fresh apartment, `S_FALSE` is one this thread already had - both are
    fine. Anything negative is a refusal and is reported rather than raised: a client
    that cannot have an apartment is still a client, and the caller can say what went
    wrong instead of dying inside a thread nobody is watching.
    """
    if sys.platform != "win32":
        return S_OK
    try:
        import ctypes

        ole32 = ctypes.WinDLL("ole32")
        ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        ole32.CoInitializeEx.restype = ctypes.c_long
        return int(ole32.CoInitializeEx(None, COINIT_APARTMENTTHREADED | COINIT_DISABLE_OLE1DDE))
    except Exception:
        return -1


def close_com() -> None:
    """Close the apartment this thread opened. Paired with one successful initialise."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.WinDLL("ole32").CoUninitialize()
    except Exception:
        pass


class DesktopThread:
    """The one thread that drives the desktop: it builds the actor and runs every call.

    Calls are submitted with `submit`, waited on with `call` (a caller that is not the
    loop, such as a script) or awaited with `acall` (the loop, which must not block).
    A call made from the desktop thread itself runs where it stands, so a call that
    reaches back in - a callback from inside the actor - cannot deadlock on itself.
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
        self._stopped = False
        # What the apartment call answered on the thread, and which thread that was.
        # None until the thread has started, so "not started" and "started, refused"
        # are different answers rather than both reading as zero.
        self.com: int | None = None
        self.ident: int | None = None

    # -- lifecycle ----------------------------------------------------------

    def start(self) -> None:
        """Start the thread if it is not running. Starting twice starts one thread."""
        with self._lock:
            self._stopped = False
            if self._thread is not None and self._thread.is_alive():
                return
            self._thread = threading.Thread(target=self._serve, name=self.name, daemon=True)
            self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        """Ask the thread to finish, and refuse anything still queued behind it."""
        thread = self._thread
        with self._lock:
            self._stopped = True
        if thread is None:
            return
        self._queue.put(None)
        thread.join(timeout)
        with self._lock:
            if not thread.is_alive():
                self._thread = None

    @property
    def running(self) -> bool:
        thread = self._thread
        return thread is not None and thread.is_alive()

    def _serve(self) -> None:
        self.ident = threading.get_ident()
        try:
            self.com = int(self._com())
        except Exception:
            self.com = -1
        try:
            while True:
                item = self._queue.get()
                if item is None:
                    return
                work, args, future = item
                if not future.set_running_or_notify_cancel():
                    continue
                try:
                    future.set_result(work(*args))
                except BaseException as exc:  # a refusal is the caller's to read, not a dead thread
                    future.set_exception(exc)
        finally:
            self._refuse_the_rest()
            if self.com is not None and self.com >= 0:
                try:
                    self._uncom()
                except Exception:
                    pass

    def _refuse_the_rest(self) -> None:
        """Nothing queued behind a stopped thread is carried out, and nobody waits for it."""
        while True:
            try:
                item = self._queue.get_nowait()
            except queue.Empty:
                return
            if item is None:
                continue
            _work, _args, future = item
            if not future.done():
                future.set_exception(DesktopStopped("the desktop thread stopped before this call ran"))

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
            stopped.set_exception(DesktopStopped("the desktop thread has been stopped"))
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
        accessibility objects of the apartment that made it, and a client that builds
        them here and drives them there is the shape this module exists to remove.
        """
        return self.call(factory, *args)

    def _on_this_thread(self) -> bool:
        return self._thread is not None and threading.get_ident() == self.ident


_DESKTOP: DesktopThread | None = None
_LOCK = threading.Lock()


def desktop() -> DesktopThread:
    """The process's desktop thread, started on first use."""
    global _DESKTOP
    with _LOCK:
        if _DESKTOP is None:
            _DESKTOP = DesktopThread()
        _DESKTOP.start()
        return _DESKTOP


def reset() -> None:
    """Forget the process's desktop thread. For a test that wants one of its own."""
    global _DESKTOP
    with _LOCK:
        if _DESKTOP is not None:
            _DESKTOP.stop()
        _DESKTOP = None


async def on_the_desktop(work: Callable[..., T], *args: Any) -> T:
    """Carry out a desktop call off the loop, on the one thread that owns the desktop."""
    return await desktop().acall(work, *args)


def on_the_desktop_now(work: Callable[..., T], *args: Any) -> T:
    """The same, for a caller that is not a loop and can wait here."""
    return desktop().call(work, *args)
