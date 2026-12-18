import asyncio

import pytest

from drishti.elements import ElementTable
from drishti.engine.brain_budget import Budget, GIB, PLANNER, SMALL, VISION
from drishti.engine.role_brains import (
    Exhausted,
    Quota,
    RoleChains,
    RolePlanner,
    Rung,
    Unusable,
    checked_plan,
    checked_route,
    configured_chains,
)
from drishti.engine.types import Frame, Message


ROLES = ("router", "vision", "planner")


def test_budget_never_selects_an_unpulled_or_oversized_model():
    lean = Budget(4 * GIB, 3 * GIB, "none confirmed", None, "ready", frozenset({SMALL, VISION, "qwen3-vl:8b"}))
    assert lean.local == {"router": SMALL, "planner": SMALL}
    normal = Budget(12 * GIB, 7 * GIB, "unproven", None, "ready", frozenset({SMALL, PLANNER, VISION}))
    assert normal.tier == "cpu-small"
    assert set(normal.local) == set(ROLES)
    assert [r.vendor for r in configured_chains(groq="dummy", openrouter="dummy").rungs["vision"]] == [
        "groq",
        "openrouter",
    ]
    assert not configured_chains().rungs["vision"]
    assert Budget(2 * GIB, GIB, "none", None, "ready", normal.pulled).local == {}


@pytest.mark.parametrize("role", ROLES)
@pytest.mark.parametrize("broken", (0, 1, 2))
def test_break_every_rung_no_silent_retries(role, broken):
    called, events = [], []
    rungs = tuple(
        Rung(vendor, f"r{i}", 0.08, first_seconds=0.02) for i, vendor in enumerate(("groq", "openrouter", "ollama"))
    )

    async def fake(rung, role_arg, messages, frames, limit):
        assert role_arg == role
        called.append(rung.model)
        i = int(rung.model[1:])
        if i < broken:
            yield '{"route":"made-up"}'
        elif i == broken:
            await asyncio.sleep(1)
        else:
            yield '{"route":"screen"}'

    async def run():
        chains = RoleChains({role: rungs}, call=fake)

        def log(event, **data):
            events.append(data)

        if broken == 2:
            with pytest.raises(Exhausted):
                await chains.answer(role, [], checked_route, log)
        else:
            assert await chains.answer(role, [], checked_route, log) == "screen"

    asyncio.run(run())
    assert called == [f"r{i}" for i in range(min(3, broken + 2))]
    assert events[broken]["reason"] == "timeout"
    assert all(e["reason"] == "unusable" for e in events[:broken])
    if broken < 2:
        assert events[-1]["decision"] == "answered"
        assert events[-1]["first_useful_ms"] >= events[-1]["elapsed_ms"]


def test_quota_switches_to_local_once_and_does_not_retry_cloud():
    calls, logs, notices = [], [], []

    async def fake(rung, role, messages, frames, limit):
        calls.append(rung.vendor)
        if rung.vendor == "groq":
            raise Quota(60)
        yield '{"route":"plan"}'

    async def notice():
        notices.append(True)

    async def run():
        chains = RoleChains({"router": (Rung("groq", "q", 1), Rung("ollama", SMALL, 1))}, call=fake)
        for _ in range(2):
            assert (
                await chains.answer("router", [], checked_route, lambda event, **d: logs.append(d), notice=notice)
                == "plan"
            )

    asyncio.run(run())
    assert calls == ["groq", "ollama", "ollama"]
    assert len(notices) == 2  # one per request here; RolePlanner deduplicates per task
    assert [d.get("reason") for d in logs] == ["quota", None, "quota_cooldown", None]


FRAME = Frame(b"fake jpeg", 640, 360, 0)
TABLE = ElementTable("probe", 0, 640, 360, {1: {"name": "Delete"}, 2: {"name": "Save"}})


def test_well_formed_but_wrong_screen_action_is_a_failure():
    for output in ("press #1", "click 12 12", 'done "saved"', "press #3"):
        with pytest.raises(Unusable):
            checked_plan(output, frame=FRAME, table=TABLE, space="pixels", on_first_turn=True, goal="Click Save")
    assert (
        checked_plan("press #2", frame=FRAME, table=TABLE, space="pixels", on_first_turn=True, goal="Click Save")
        == "press #2\n"
    )


@pytest.mark.parametrize("picture", (True, False))
def test_one_call_with_first_token_pill_before_validated_plan(picture):
    order = []
    payload = (
        '{"steps":["Read the visible buttons"],"next":"say \\"The Save button is visible.\\"","controls":["Save"]}'
        if picture
        else '{"steps":["Click Save"],"next":"press #2"}'
    )
    goal = "What icon is visible?" if picture else "Click Save"
    expected = "vision" if picture else "planner"

    async def fake(rung, role, messages, frames, limit):
        order.append(("request", role, len(frames)))
        yield payload[:30]
        assert order[-1] == "pill"
        order.append("tail")
        yield payload[30:]

    async def response():
        order.append("pill")

    async def notice():
        raise AssertionError("no fallback on happy path")

    async def run():
        chain = RoleChains({role: (Rung("groq", "q", 1),) for role in ROLES}, call=fake)
        model = RolePlanner(chain, notice, response)
        model.speech_end = __import__("time").monotonic()
        result = [
            line
            async for line in model.turn(
                [Message("system", "instructions"), Message("user", goal)],
                frames=[FRAME],
                goal=goal,
                table=TABLE,
                space="pixels",
                first=True,
                log=lambda kind, **d: order.append(d.get("milestone", kind)),
                max_tokens=180,
                cancelled=lambda: False,
            )
        ]
        assert model.complete_plan
        order.append(("dispatch", result))

    asyncio.run(run())
    assert order[1:7] == [
        ("request", expected, int(picture)),
        "first_token",
        "pill",
        "tail",
        "brain_rung",
        "complete_validated_plan",
    ]
    assert order[-1][0] == "dispatch"


def test_partial_valid_stream_never_reaches_executor_before_fallback():
    events = []

    async def fake(rung, role, messages, frames, limit):
        if rung.vendor == "groq":
            yield '{"steps":["Click save"],"next":"press #1"}'
            return  # complete JSON, but wrong control
        yield '{"steps":["Click save"],'
        yield '"next":"press #2"}'

    async def notice():
        events.append("notice")

    async def run():
        chain = RoleChains({"planner": (Rung("groq", "bad", 1), Rung("ollama", "good", 1))}, call=fake)
        model = RolePlanner(chain, notice, notice)
        result = [
            line
            async for line in model.turn(
                [Message("system", "system"), Message("user", "Click Save")],
                frames=[FRAME],
                goal="Click Save",
                table=TABLE,
                space="pixels",
                first=True,
                log=lambda kind, **d: events.append(d.get("reason") or d["decision"]) if kind == "brain_rung" else None,
                max_tokens=180,
                cancelled=lambda: False,
            )
        ]
        assert result == ["press #2\n"]

    asyncio.run(run())
    assert events == ["notice", "unusable", "notice", "answered"]


def test_proactive_headroom_goes_directly_to_second_host():
    import httpx

    from drishti.engine.role_brains import _rate_sink

    calls, logs = [], []

    async def fake(rung, role, messages, frames, limit):
        calls.append(rung.vendor)
        if rung.vendor == "groq":
            callback = _rate_sink.get()
            assert callback is not None
            callback(
                httpx.Headers({"x-ratelimit-remaining-tokens": "2404", "x-ratelimit-reset-tokens": "47.905s"}), 200
            )
        yield '{"route":"screen"}'

    async def run():
        chain = RoleChains({"vision": (Rung("groq", "q", 1), Rung("openrouter", "r:free", 1))}, call=fake)
        for _ in range(2):
            await chain.answer("vision", [], checked_route, lambda e, **d: logs.append(d), frames=[FRAME])

    asyncio.run(run())
    assert calls == ["groq", "openrouter"]
    assert logs[1]["reason"] == "quota_headroom"
    assert logs[1]["tokens_remaining"] == 2404


def test_rate_limit_waits_for_longer_token_reset(monkeypatch):
    import httpx
    import time

    from drishti.engine import role_brains

    def mocked(request):
        return httpx.Response(
            429,
            headers={"Retry-After": "6", "x-ratelimit-reset-tokens": "47.905s", "x-ratelimit-remaining-requests": "45"},
            json={"error": {"code": "rate_limit_exceeded"}},
        )

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(mocked)) as client:
            monkeypatch.setattr(role_brains, "cloud_client", lambda _: client)
            rung = Rung("groq", "q", 1, "test-key")
            chain = RoleChains({"vision": (rung,)})
            events = []
            with pytest.raises(Exhausted):
                await chain.answer(
                    "vision", [Message("user", "label")], checked_route, lambda e, **d: events.append(d), frames=[FRAME]
                )
            assert chain.cooldown[("groq", "q")] - time.monotonic() > 47
            assert events[0]["http_status"] == 429
            assert events[0]["retry_after_s"] == 6
            assert events[0]["token_reset_s"] == 47.905

    asyncio.run(run())


def test_busy_state_reuses_configured_tts_exactly_once(tmp_path):
    from drishti.config import Config
    from drishti.server.session import Session

    events, spoken = [], []

    class Voice:
        def speak(self, sentence):
            spoken.append(sentence)

    class Socket:
        async def send(self, payload):
            events.append(__import__("json").loads(payload))

    cfg = Config(data_dir=str(tmp_path))
    cfg.status_tts = Voice()
    sentence = "The model is busy right now. Try again in a moment."

    async def run():
        session = Session(cfg, Socket())
        try:
            await session.say_model_busy(sentence)
            assert session.status == "Model busy"
        finally:
            session.tasks.close()

    asyncio.run(run())
    assert spoken == [sentence]
    assert [event["type"] for event in events] == ["computer.label.updated", "error"]
    assert events[-1]["data"]["message"] == sentence


@pytest.mark.parametrize(
    "phrase",
    (
        "look",
        "look again",
        "take another look",
        "check the screen",
        "refresh the view",
        "malli choodu",
        "screen malli chudu",
        "మళ్లీ చూడు",
        "स्क्रीन फिर से देखो",
    ),
)
def test_ordinary_look_again_phrases(phrase):
    from drishti.engine.role_brains import fresh_look

    assert fresh_look(phrase)
    assert not fresh_look("look up train fares")


def test_json_fence_allowed_only_when_it_is_the_entire_response():
    wrapped = '```json\n{"route":"screen"}\n```'
    assert checked_route(wrapped) == "screen"
    for response in ("I looked.\n" + wrapped, wrapped + "\nAs requested.", wrapped.removesuffix("```")):
        with pytest.raises(Unusable):
            checked_route(response)


def test_eight_turn_routing_trace_uses_two_images_and_never_stale_labels():
    import json
    from drishti.harness import jpeg_bytes
    from drishti.engine.role_brains import PictureKey, cache_valid, picture_key

    counts = {"turns": 0, "model_calls": 0, "image_calls": 0}
    frame = Frame(jpeg_bytes(), 640, 360, 1)
    ax = ElementTable("ax", 1, 640, 360, {2: {"name": "Save", "x": 50, "y": 8, "w": 30, "h": 20}})
    moved = ElementTable("next", 2, 640, 360, {2: {"name": "Save", "x": 450, "y": 8, "w": 30, "h": 20}})
    a = picture_key(frame, ax)
    assert isinstance(a, PictureKey)
    assert not cache_valid(a, picture_key(frame, moved))  # layout change even if same JPEG
    assert cache_valid(picture_key(frame, None), picture_key(frame, None))
    assert not cache_valid(picture_key(frame, None), picture_key(Frame(jpeg_bytes(shade=40), 640, 360, 2), None))

    async def fake(rung, role, messages, images, limit):
        counts["model_calls"] += 1
        counts["image_calls"] += len(images)
        reply = {"steps": ["Press Save"], "next": "press #2"}
        if images:
            reply["controls"] = ["Save"]
        yield json.dumps(reply)

    async def noop():
        pass

    async def run():
        chains = RoleChains({role: (Rung("groq", "q", 1),) for role in ROLES}, call=fake)
        model = RolePlanner(chains, noop, noop)
        # Four independent AX-only turns, then a visual task and 2 stable
        # follow-ups plus a move that changes the control's actual rectangle.
        for i in range(8):
            first = i <= 4
            prompt = "Click Save" if i < 4 else "Look again and click Save"
            table = moved if i == 7 else ax
            lines = [
                line
                async for line in model.turn(
                    [Message("user", prompt)],
                    frames=[frame],
                    goal=prompt,
                    table=table,
                    space="pixels",
                    first=first,
                    log=lambda *_a, **_k: None,
                    max_tokens=180,
                    cancelled=lambda: False,
                )
            ]
            assert lines == ["press #2\n"]
            counts["turns"] += 1

    asyncio.run(run())
    assert counts == {"turns": 8, "model_calls": 8, "image_calls": 2}
    print("routing trace:", counts)


def test_planner_look_requests_one_extra_model_call_and_no_command_until_then():
    order = []

    async def fake(rung, role, messages, images, limit):
        order.append((role, len(images)))
        if role == "planner":
            yield '{"steps":["Inspect the controls"],"next":"look"}'
        else:
            yield '{"steps":["Press Save"],"next":"press #2","controls":["Save"]}'

    async def noop():
        pass

    async def run():
        chains = RoleChains({role: (Rung("groq", "q", 1),) for role in ROLES}, call=fake)
        model = RolePlanner(chains, noop, noop)
        lines = [
            line
            async for line in model.turn(
                [Message("user", "Click Save")],
                frames=[FRAME],
                goal="Click Save",
                table=TABLE,
                space="pixels",
                first=True,
                log=lambda *_a, **_k: None,
                max_tokens=180,
                cancelled=lambda: False,
            )
        ]
        assert lines == ["press #2\n"]

    asyncio.run(run())
    assert order == [("planner", 0), ("vision", 1)]


def test_a_read_only_answer_is_not_closed_by_a_done_this_code_writes():
    """An answer changes no pixels, so a `done` this code added for it would be a
    completion claim with no effect behind it. The planner closes it, later."""

    async def fake(rung, role, messages, images, limit):
        yield '{"steps":["Read the total"],"next":"say \\"It is 41 rupees.\\""}'

    async def noop():
        pass

    async def run():
        chains = RoleChains({role: (Rung("groq", "q", 1),) for role in ROLES}, call=fake)
        model = RolePlanner(chains, noop, noop)
        lines = [
            line
            async for line in model.turn(
                [Message("user", "What is the total?")],
                frames=[FRAME],
                goal="What is the total?",
                table=TABLE,
                space="pixels",
                first=True,
                log=lambda *_a, **_k: None,
                max_tokens=180,
                cancelled=lambda: False,
            )
        ]
        assert lines == ['say "It is 41 rupees."\n'], lines
        assert not any(line.startswith("done") for line in lines), (
            "the adapter wrote a completion claim for an answer that changed nothing"
        )

    asyncio.run(run())


def test_a_config_holding_a_runtime_chain_still_writes_a_json_log():
    import json

    from drishti.config import Config

    cfg = Config()
    cfg.adaptive_chains = object()
    cfg.status_tts = object()
    written = json.dumps(cfg.public_dict())
    assert "adaptive_chains" not in written and "status_tts" not in written, written


def test_the_flag_names_the_loop_it_needs_and_a_plain_serve_is_untouched(monkeypatch, capsys):
    from drishti import cli, server

    reached = {}

    async def fake_serve(host, port, cfg, *, on_listening=None):
        reached["served"] = True
        return 0

    monkeypatch.setattr(server, "serve", fake_serve)
    monkeypatch.delenv("DRISHTI_ENGINE", raising=False)

    refused = cli.build_parser().parse_args(["serve", "--adaptive-brains"])
    assert cli._cmd_serve(refused) == 2
    said = [line for line in capsys.readouterr().err.splitlines() if line.strip()]
    assert len(said) == 1, said
    assert "DRISHTI_ENGINE=vendored" in said[0], said[0]

    assert cli._cmd_serve(cli.build_parser().parse_args(["serve", "--port", "8799"])) == 0
    assert reached.get("served"), "a plain serve was refused by the adaptive guard"
