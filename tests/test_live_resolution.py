"""Which `live` the CLI means.

`drishti live` is the session loop: hold, talk, release, see, act. It lives in
src/drishti/live.py and cli.py, lanes.py and session_build.py import
LiveSession from it.

The provider package that talks to the models (agent, base, fake, gemini,
openai, qwen, resolve) is a different thing with a confusingly similar name,
and it moves into src/drishti/engine/live/ - under `engine`, where the other
engine packages live. A package at src/drishti/live/ instead would shadow the
module of that name and quietly change what `drishti live` runs, so this test
pins the resolution: the name `drishti.live` is the session loop's module file,
and the engine's provider package is a separate module that nobody imports as
`drishti.live`.
"""

from __future__ import annotations

import importlib
import importlib.util
from pathlib import Path
import inspect


def test_drishti_live_is_the_session_loop_module() -> None:
    live = importlib.import_module("drishti.live")
    spec = live.__spec__
    assert spec is not None and spec.origin is not None
    # A module file, not a package: src/drishti/live.py, never src/drishti/live/.
    # Compared by path parts, not by a "/"-joined suffix: on Windows the origin
    # is D:\...\src\drishti\live.py and a forward-slash suffix never matches.
    origin = Path(spec.origin)
    assert (origin.parent.name, origin.name) == ("drishti", "live.py"), spec.origin
    assert hasattr(live, "LiveSession")


def test_the_cli_and_the_lanes_use_that_same_class() -> None:
    live = importlib.import_module("drishti.live")
    lanes = importlib.import_module("drishti.lanes")
    build = importlib.import_module("drishti.session_build")
    assert lanes.LiveSession is live.LiveSession
    assert build.LiveSession is live.LiveSession
    # cli imports it inside the command, so the identity is not on the module.
    cli_source = inspect.getsource(importlib.import_module("drishti.cli"))
    assert "from .live import LiveSession" in cli_source


def test_the_engines_provider_package_is_not_the_session_loop() -> None:
    """When the provider package lands under engine/, it must not be `drishti.live`."""
    live = importlib.import_module("drishti.live")
    found = importlib.util.find_spec("drishti.engine.live")
    if found is None:  # not ported yet
        return
    engine_live = importlib.import_module("drishti.engine.live")
    assert engine_live is not live
    assert engine_live.__spec__ is not None and engine_live.__spec__.origin is not None
    # Path parts, not a "/"-joined substring: on Windows the origin is
    # D:\...\src\drishti\engine\live\__init__.py and "engine/live" never matches it.
    origin = Path(engine_live.__spec__.origin)
    assert (origin.parent.parent.name, origin.parent.name) == ("engine", "live"), engine_live.__spec__.origin
