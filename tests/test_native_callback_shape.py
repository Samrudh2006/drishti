"""A callback handed to native code does nothing but collect.

`EnumWindows` and its family call back into Python while the kernel holds a lock and
while the handles in the callback's arguments are only as valid as the moment they were
passed. A read of a window title inside that callback faulted with an access violation
(0xC0000005) on the Windows lane, and an access violation is not an exception: it
unwinds through the Python frame that is on the stack and takes the process with it. The
same shape kills the process from a low-level input hook, which runs on every keyboard
and mouse event on the machine, and from a window procedure, which runs on the message
pump.

So the rule this file enforces is a shape, not a behaviour: a callback appends what it
was handed and returns. Every question about what it collected - is the handle still
alive, what is its class, what is its title, what is its box - is asked after the native
call has returned, where a stale handle costs a name instead of the process.

Two halves, because either one alone can be gamed:

* a callback may not call anything but the collect methods and the calls native code
  requires of it (`CallNextHookEx`, `DefWindowProcW`, the wake that lets the pump drain);
* a callback must actually collect, or be a pure pass-through with no work in it, so a
  file cannot satisfy the first half by giving up on the job.

The callbacks are found by walking the source, not by a hand-written list, so a new one
added tomorrow fails this file until somebody judges it. A crash test would need Windows
and would be flaky; a shape test runs everywhere and cannot be.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "drishti"

# Methods that put something in a collection and do nothing else. `append` on a list or
# a deque cannot fault, cannot block on a lock of ours, and cannot call back into Python.
COLLECTING = frozenset({"append", "appendleft", "extend", "add", "put", "put_nowait"})

# The calls native code requires of the callback itself, and the reads of what it was
# handed. Each is here because the callback cannot do its job without it, and none of
# them can fault on a stale handle: they pass the message's own values straight through.
REQUIRED = frozenset(
    {
        # A hook procedure has to pass the event on, or the person's keys stop arriving.
        "CallNextHookEx",
        # A window procedure has to hand back what it does not handle.
        "DefWindowProcW",
        # The wake that tells the pump there is something to drain. It answers FALSE for
        # a thread that has gone, which is the answer, not a fault.
        "PostThreadMessageW",
        # The same calls, held on the object rather than looked up per key or per message.
        "_def_proc",
        "_post_wake",
        "_next_hook",
        # Reading the struct native code handed us, which is valid only inside the call.
        "from_address",
        "cast",
        "POINTER",
        # Conversions of those fields, which can raise harmlessly and cannot fault.
        "int",
        "bool",
        "str",
        "len",
        # A lookup in a module-level table, which is a dict read and nothing else.
        "get",
        # The Mac tap: reading the event native code handed us, which is valid only inside
        # the call, and re-enabling a tap macOS disabled - a deaf tap is no stop at all.
        "CGEventGetIntegerValueField",
        "CGEventTapEnable",
        # Pure parsers: checked by the same rule, without the collect requirement.
        "key_event",
        "mouse_event",
    }
)

# Helpers a callback is allowed to call. They are held to the same shape, because a
# callback that hands its work to a helper has not made the work safe.
PURE_HELPERS = (
    ("src/drishti/act/interrupt_win.py", "key_event"),
    ("src/drishti/act/interrupt_win.py", "mouse_event"),
)

# Statements that do work a callback must not do: iterate (unbounded in time), hold a
# lock, raise, allocate a generator, or define a closure.
FORBIDDEN = (
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.With,
    ast.AsyncWith,
    ast.Raise,
    ast.Assert,
    ast.Yield,
    ast.YieldFrom,
    ast.Lambda,
    ast.ListComp,
    ast.SetComp,
    ast.DictComp,
    ast.GeneratorExp,
    ast.Delete,
    ast.Global,
)

# The native functions that take a Python callable. A call to one of these is a callback
# site, and whatever it is handed has to be in CALLBACKS below.
NATIVE_TAKERS = frozenset(
    {
        "EnumWindows",
        "EnumChildWindows",
        "EnumDesktopWindows",
        "EnumThreadWindows",
        "EnumDisplayMonitors",
        "EnumMonitors",
        "SetWindowsHookExW",
        "SetWindowsHookExA",
        "SetWinEventHook",
        "RegisterClassW",
        "RegisterClassExW",
        "SetTimer",
        "timeSetEvent",
        "CreateThread",
        "_beginthreadex",
        # macOS: an event tap, and the display reconfiguration and run-loop timers.
        "CGEventTapCreate",
        "CGDisplayRegisterReconfigurationCallback",
        "CFRunLoopTimerCreate",
        "AXObserverCreate",
        # GLib: the two ways a source calls back into Python.
        "g_timeout_add",
        "g_idle_add",
    }
)

PROTO = frozenset({"CFUNCTYPE", "WINFUNCTYPE"})


# -- the registry -----------------------------------------------------------
#
# One entry per callback the product hands to native code, with what native code calls
# it and what its body is allowed to be. `shape` is "collect" (append and return) or
# "pass-through" (a single required call and nothing else).

CALLBACKS: tuple[dict[str, str], ...] = (
    {
        "file": "src/drishti/act/interrupt_win.py",
        "in": "run_hook",
        "name": "keyboard_proc",
        "native": "WH_KEYBOARD_LL hook, on every key on the machine",
        "shape": "collect",
    },
    {
        "file": "src/drishti/act/interrupt_win.py",
        "in": "run_hook",
        "name": "mouse_proc",
        "native": "WH_MOUSE_LL hook, on every mouse event on the machine",
        "shape": "collect",
    },
    {
        "file": "src/drishti/client/hotkey.py",
        "in": "KeyboardHook",
        "name": "_callback",
        "native": "WH_KEYBOARD_LL hook, on every key on the machine",
        "shape": "collect",
    },
    {
        "file": "src/drishti/act/interrupt.py",
        "in": "_run_quartz",
        "name": "callback",
        "native": "CGEventTapCreate listen-only tap, on every key and click on the Mac",
        "shape": "collect",
    },
    {
        "file": "src/drishti/pill/win.py",
        "in": "PillWindow",
        "name": "_default_proc",
        "native": "WNDPROC, called by DispatchMessageW on the panel's message pump",
        "shape": "collect",
    },
    {
        "file": "src/drishti/clickmark.py",
        "in": "MarkWindow",
        "name": "_proc",
        "native": "WNDPROC, called by DispatchMessageW on the mark's message pump",
        "shape": "pass-through",
    },
    {
        "file": "src/drishti/structure/win_windows.py",
        "in": "list_windows",
        "name": "collect",
        "native": "EnumWindows",
        "shape": "collect",
    },
    {
        "file": "src/drishti/capture/vault_windows.py",
        "in": "seen_windows",
        "name": "collect",
        "native": "EnumWindows, to find a password manager's window",
        "shape": "collect",
    },
    {
        "file": "src/drishti/actor.py",
        "in": "_visible_titles",
        "name": "collect",
        "native": "EnumWindows",
        "shape": "collect",
    },
    {
        "file": "src/drishti/actor.py",
        "in": "_window_of",
        "name": "collect",
        "native": "EnumWindows",
        "shape": "collect",
    },
    {
        "file": "src/drishti/actor.py",
        "in": "windows_of",
        "name": "collect",
        "native": "EnumWindows",
        "shape": "collect",
    },
    {
        "file": "src/drishti/closing.py",
        "in": "windows",
        "name": "collect",
        "native": "EnumWindows",
        "shape": "collect",
    },
    {
        "file": "src/drishti/act/win_post.py",
        "in": "_top_window",
        "name": "collect",
        "native": "EnumWindows",
        "shape": "collect",
    },
    {
        "file": "src/drishti/capture/displays_win.py",
        "in": "list_displays",
        "name": "collect",
        "native": "EnumDisplayMonitors",
        "shape": "collect",
    },
)

# Sites that are still wrong, with what they do instead. A fix deletes its line, and the
# test below fails if a line is left behind for a site that has been fixed: the list is
# the work, not a permission.
KNOWN_OPEN: tuple[tuple[str, str, str], ...] = (
)


def _sources() -> list[Path]:
    return sorted(path for path in SRC.rglob("*.py") if "__pycache__" not in path.parts)


def _rel(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def _call_name(node: ast.Call) -> str | None:
    """The name a call is made by: `foo(...)` -> foo, `a.b.foo(...)` -> foo."""
    func = node.func
    if isinstance(func, ast.Attribute):
        return func.attr
    if isinstance(func, ast.Name):
        return func.id
    return None


def _is_proto_call(node: ast.AST) -> bool:
    """Whether this call makes a callback type, directly or through `getattr`."""
    if not isinstance(node, ast.Call):
        return False
    name = _call_name(node)
    if name in PROTO:
        return True
    if name == "getattr":
        return any(isinstance(arg, ast.Constant) and arg.value in PROTO for arg in node.args)
    if isinstance(node.func, ast.Call):
        return _is_proto_call(node.func)
    return False


def _proto_names(tree: ast.Module) -> set[str]:
    """Every name in the module that holds a callback type, e.g. `_EnumProc = ...`."""
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and _is_proto_call(node.value):
            names.update(target.id for target in node.targets if isinstance(target, ast.Name))
        elif isinstance(node, ast.AnnAssign) and node.value is not None and _is_proto_call(node.value):
            if isinstance(node.target, ast.Name):
                names.add(node.target.id)
    return names


class _Module:
    """One parsed file, with the lookups the discovery needs."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.rel = _rel(path)
        self.tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        self.parents: dict[ast.AST, ast.AST] = {}
        for node in ast.walk(self.tree):
            for child in ast.iter_child_nodes(node):
                self.parents[child] = node
        self.defs: dict[str, list[ast.FunctionDef]] = {}
        for node in ast.walk(self.tree):
            if isinstance(node, ast.FunctionDef):
                self.defs.setdefault(node.name, []).append(node)
        self.assigns: dict[str, list[ast.expr]] = {}
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        self.assigns.setdefault(target.id, []).append(node.value)
        self.takers = NATIVE_TAKERS | _proto_names(self.tree)

    def enclosing(self, node: ast.AST) -> str:
        """The name of the function or class this node sits in, or "" at the top."""
        seen = self.parents.get(node)
        while seen is not None:
            if isinstance(seen, (ast.FunctionDef, ast.ClassDef)):
                return seen.name
            seen = self.parents.get(seen)
        return ""

    def find(self, name: str, in_: str) -> ast.FunctionDef | None:
        """The function `name`, nested somewhere inside `in_` (a function or a class)."""
        for candidate in self.defs.get(name, []):
            seen: ast.AST | None = self.parents.get(candidate)
            while seen is not None:
                if isinstance(seen, (ast.FunctionDef, ast.ClassDef)) and seen.name == in_:
                    return candidate
                seen = self.parents.get(seen)
        return None

    def resolve(self, node: ast.AST, depth: int = 0) -> list[ast.FunctionDef]:
        """The functions this expression ends up handing to native code."""
        if depth > 6:
            return []
        if isinstance(node, ast.Name):
            found: list[ast.FunctionDef] = []
            for value in self.assigns.get(node.id, []):
                found.extend(self.resolve(value, depth + 1))
            if not found:
                found = list(self.defs.get(node.id, []))
            return found
        if isinstance(node, ast.Attribute):
            return list(self.defs.get(node.attr, []))
        if isinstance(node, ast.Call):
            found = []
            for arg in node.args:
                found.extend(self.resolve(arg, depth + 1))
            return found
        return []

    def sites(self) -> list[tuple[ast.FunctionDef, str]]:
        """Every function this file hands to native code, with the call that takes it."""
        found: list[tuple[ast.FunctionDef, str]] = []
        for node in ast.walk(self.tree):
            if not isinstance(node, ast.Call):
                continue
            name = _call_name(node)
            if name not in self.takers:
                continue
            for arg in node.args:
                for function in self.resolve(arg):
                    found.append((function, name))
        # A callback installed by decorating the definition is the same thing.
        for node in ast.walk(self.tree):
            if isinstance(node, ast.FunctionDef):
                for decorator in node.decorator_list:
                    if _is_proto_call(decorator):
                        found.append((node, "decorator"))
        return found


def _modules() -> list[_Module]:
    return [_Module(path) for path in _sources()]


def _offences(function: ast.FunctionDef) -> list[str]:
    """Everything in this callback's body that is not collecting or a required call."""
    problems: list[str] = []
    # The body only: a decorator is how the callback is made, not work it does.
    body: list[ast.AST] = []
    for statement in function.body:
        body.extend(ast.walk(statement))
    for node in body:
        if isinstance(node, FORBIDDEN):
            problems.append(f"line {node.lineno}: {type(node).__name__} does work a callback must not do")
        elif isinstance(node, ast.Call):
            name = _call_name(node)
            if name is None:
                problems.append(f"line {node.lineno}: a call on a computed value")
            elif name not in COLLECTING and name not in REQUIRED:
                problems.append(f"line {node.lineno}: calls {name}(), which is neither collecting nor required")
        elif isinstance(node, ast.Try):
            for handler in node.handlers:
                if not all(isinstance(inner, (ast.Pass, ast.Expr)) for inner in handler.body):
                    problems.append(f"line {handler.lineno}: an except block that does something")
    return problems


def _collects(function: ast.FunctionDef) -> bool:
    for node in ast.walk(function):
        if isinstance(node, ast.Call) and _call_name(node) in COLLECTING:
            return True
    return False


def _passes_through(function: ast.FunctionDef) -> bool:
    """A single `return <required call>` and nothing else."""
    body = [statement for statement in function.body if not isinstance(statement, ast.Expr)]
    if len(body) != 1 or not isinstance(body[0], ast.Return):
        return False
    value = body[0].value
    # `return int(DefWindowProcW(...) or 0)` is the same pass-through, with the handle as
    # a number and a None answered as zero.
    for _ in range(4):
        if isinstance(value, ast.BoolOp) and value.values:
            value = value.values[0]
        elif isinstance(value, ast.Call) and _call_name(value) in {"int", "bool"} and value.args:
            value = value.args[0]
        else:
            break
    if not isinstance(value, ast.Call) or _call_name(value) not in REQUIRED:
        return False
    return not [node for node in ast.walk(function) if isinstance(node, (ast.If, ast.Try, ast.For))]


@pytest.fixture(scope="module")
def modules() -> list[_Module]:
    return _modules()


def _entry(module: _Module, name: str, in_: str) -> ast.FunctionDef | None:
    return module.find(name, in_)


def test_every_callback_the_source_hands_to_native_code_is_judged(modules: list[_Module]) -> None:
    """A new callback fails here until it is in CALLBACKS with what its body may be."""
    judged = {(entry["file"], entry["name"], entry["in"]) for entry in CALLBACKS}
    unjudged: list[str] = []
    for module in modules:
        for function, taker in module.sites():
            key = (module.rel, function.name, module.enclosing(function))
            if key in judged:
                continue
            # A `visit` nested inside another function is named by that function, and the
            # enclosing name of a method is its class: both are how the registry keys them.
            if any(key[0] == file and key[1] == name and (key[2] == in_ or not in_) for file, name, in_ in judged):
                continue
            unjudged.append(f"{module.rel}:{function.lineno}: {function.name}() handed to {taker}")
    assert not unjudged, (
        "these functions are handed to native code and are not in CALLBACKS, so nothing checks "
        "what they do inside the call:\n  " + "\n  ".join(unjudged)
    )


def test_every_registered_callback_is_still_there(modules: list[_Module]) -> None:
    """A registry entry that no longer resolves is a guard covering a file that moved."""
    by_file = {module.rel: module for module in modules}
    missing: list[str] = []
    for entry in CALLBACKS:
        module = by_file.get(entry["file"])
        if module is None or _entry(module, entry["name"], entry["in"]) is None:
            missing.append(f"{entry['file']}: {entry['in']}.{entry['name']}")
    assert not missing, "the registry names callbacks that are not in the source:\n  " + "\n  ".join(missing)


def test_no_callback_does_work_inside_the_native_call(modules: list[_Module]) -> None:
    """The rule: append what you were handed, return, and ask your questions afterwards."""
    by_file = {module.rel: module for module in modules}
    open_sites = set(KNOWN_OPEN)
    broken: list[str] = []
    for entry in CALLBACKS:
        key = (entry["file"], entry["name"], entry["in"])
        if key in open_sites:
            continue
        module = by_file[entry["file"]]
        function = _entry(module, entry["name"], entry["in"])
        assert function is not None
        for problem in _offences(function):
            broken.append(f"{entry['file']}:{problem} (in {entry['name']}, called by {entry['native']})")
    assert not broken, (
        "these callbacks do work inside a call native code makes, where a fault takes the process "
        "with it:\n  " + "\n  ".join(broken)
    )


def test_no_callback_gave_up_collecting(modules: list[_Module]) -> None:
    """The other half: a callback that stopped collecting is not a callback any more.

    Without this, deleting the body of a callback would satisfy the test above. Each one
    either collects something for the caller to ask about afterwards, or is a pure
    pass-through that hands the message back with no work in it at all.
    """
    by_file = {module.rel: module for module in modules}
    open_sites = set(KNOWN_OPEN)
    idle: list[str] = []
    for entry in CALLBACKS:
        key = (entry["file"], entry["name"], entry["in"])
        if key in open_sites:
            continue
        module = by_file[entry["file"]]
        function = _entry(module, entry["name"], entry["in"])
        assert function is not None
        if entry["shape"] == "collect" and not _collects(function):
            idle.append(f"{entry['file']}: {entry['name']}() collects nothing")
        if entry["shape"] == "pass-through" and not _passes_through(function):
            idle.append(f"{entry['file']}: {entry['name']}() is registered as a pass-through but does more")
    assert not idle, "callbacks that no longer collect what they were handed:\n  " + "\n  ".join(idle)


def test_a_known_open_site_that_was_fixed_is_removed_from_the_list(modules: list[_Module]) -> None:
    """The open list is the work, not a permission: fixing one means deleting its line."""
    by_file = {module.rel: module for module in modules}
    stale: list[str] = []
    for file, name, in_ in KNOWN_OPEN:
        function = _entry(by_file[file], name, in_)
        assert function is not None, f"{file}: {in_}.{name} is gone"
        if not _offences(function):
            stale.append(f"{file}: {in_}.{name} is clean now, so its line in KNOWN_OPEN is stale")
    assert not stale, "\n  ".join(stale)


def test_the_helpers_a_callback_calls_are_safe_too(modules: list[_Module]) -> None:
    """A callback that hands its work to a helper has not made the work safe."""
    by_file = {module.rel: module for module in modules}
    problems: list[str] = []
    for file, name in PURE_HELPERS:
        function = by_file[file].defs[name][0]
        for problem in _offences(function):
            problems.append(f"{file}:{problem} (in the helper {name}())")
    assert not problems, "\n  ".join(problems)
