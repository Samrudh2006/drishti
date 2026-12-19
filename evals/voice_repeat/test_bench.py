"""Harness checks only. Not Windows or product benchmark results."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import wave

from bench import MODEL, FRAME, Turn, clip, inspect_prompt, layout_changed, score, ws_text
from report import learning, render


class Object:
    def __init__(self, messages=()):
        self.messages = messages
        self.sent = []

    async def __aiter__(self):
        for message in self.messages:
            yield message

    async def send(self, payload):
        self.sent.append(payload)


class Check(unittest.TestCase):
    def test_clear_occupies_old_preview_center(self):
        a = {"window": [60, 65, 590, 399], "tab": [1, 2, 3], "preview": [300, 180, 140, 42]}
        b = {"window": [124, 113, 590, 399], "tab": [3, 1, 2],
             "clear": [300, 180, 140, 42], "preview": [225, 350, 140, 42]}
        self.assertTrue(layout_changed(a, b))
        self.assertFalse(layout_changed(a, {**b, "clear": [600, 200, 140, 42]}))
        self.assertFalse(layout_changed(a, {**b, "tab": a["tab"]}))

    def test_does_not_credit_a_client_ack_without_a_preview_event(self):
        c = {"cmd_id": 2, "line": "press #4"}
        r = {"cmd_id": 2, "ok": True}
        held = score([], [c], [r])
        self.assertFalse(held["completed"])
        self.assertIsNone(held["wrong_click_observed"])
        self.assertEqual(held["unmatched_click_commands"], 1)
        valid = [{"kind": "activated", "control": "Preview", "text": "hello"}]
        self.assertFalse(score(valid, [c], [r])["wrong_click_observed"])
        self.assertTrue(score(valid, [c], [r])["completed"])
        wrong = valid + [{"kind": "activated", "control": "Clear"}]
        self.assertTrue(score(wrong, [c], [r])["wrong_click_observed"])
        wrong_text = [{"kind": "activated", "control": "Preview", "text": "Hello"}]
        self.assertFalse(score(wrong_text, [c], [r])["completed"])
        self.assertFalse(score([], [c], [{**r, "ok": False}])["wrong_click_observed"])

    def test_observed_learning_requires_provenance_and_prompt(self):
        baseline = dict(client_ready=True, skills_before={}, skills_after={}, accepted_offers=[],
                        lesson_before=None, lesson_after=None, planner_calls=[])
        a = {**baseline, "skills_after": {"a": "sha"}, "accepted_offers": ["a"]}
        b = {**baseline, "skills_before": {"a": "sha"}, "planner_calls": [{"skills_presented": ["a"]}]}
        self.assertIn("Run 2 received the skill", learning([a, b]))
        self.assertNotIn("Run 2 received the skill", learning([baseline, b]))
        self.assertNotIn("Run 2 received the skill", learning([a, {**b, "planner_calls": []}]))
        detail = "A skill on this machine covers this task: repeat. drishti-voice-bench: click failed once. Do this instead: reread."
        seen = inspect_prompt(json.dumps({"model": MODEL, "messages": [{"content": detail, "images": ["img"]}]}))
        self.assertEqual(seen, {"model": MODEL, "skills_presented": ["repeat"], "lesson_hint_present": True, "images": 1})

    def test_clip_is_exact_pcm_and_rejects_wrong_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            filename = Path(tmp) / "sample.wav"
            pcm = b"\x09\xff" * 2400
            with wave.open(str(filename), "wb") as f:
                f.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
                f.writeframes(pcm)
            self.assertEqual(clip(filename, hashlib.sha256(filename.read_bytes()).hexdigest()), pcm)
            with self.assertRaises(ValueError):
                clip(filename, "x" * 64)

    def test_blocked_html_cannot_claim_a_result_or_inject_markup(self):
        blocked = dict(machine={"os": "Linux", "arch": "x86_64", "logical_cpus": 1}, status="blocked",
                       runs=[], input="typed", installer_sha256="abc", release="v0.1.9",
                       task="<tag>", translation="x", timestamp_utc="now",
                       blocker={"stage": "startup", "reason": '<script>alert("x")</script>'})
        page = render(blocked)
        self.assertEqual(page.count("Not run"), 2)
        self.assertIn("&lt;tag&gt;", page)
        self.assertNotIn("<script>", page)


class AsyncChecks(unittest.IsolatedAsyncioTestCase):
    async def test_real_wire_control_sends_same_pcm_without_any_typed_text(self):
        payload = b"\x03\x05" * 2400
        paths = []
        for _ in range(2):
            relay = Turn(payload, False)
            server = Object()
            relay.result["session"] = {"voice_local": False, "provider": f"ollama:{MODEL}"}
            relay.ready.set()
            await relay.speak(server)
            self.assertTrue(relay.result["all_pcm_submitted"])
            self.assertEqual(FRAME.unpack_from(server.sent[0])[0], 2)
            self.assertEqual(json.loads(server.sent[-1])["type"], "input.audio.end")
            paths.append(server.sent[0][FRAME.size:])
        self.assertEqual(paths, [payload, payload])

    async def test_protocol_observation_tracks_terminal_and_only_keeps_real_offer(self):
        relay = Turn(None, True)
        relay.started = 1
        brain = Object([ws_text("session.created", {}),
                        ws_text("task.updated", {"task_id": 1, "state": "active", "origin": "user"}),
                        ws_text("say", {"text": 'That worked - keep it as a skill called "preview" so it repeats?'}),
                        ws_text("task.updated", {"task_id": 1, "state": "done", "origin": "user"}),
                        ws_text("say", {"text": "Saved as a skill: preview. Say it again and it runs."})])
        client = Object()
        await relay.down(client, brain)
        relay.upstream = brain
        await relay.keep_offered_skill("other")
        self.assertEqual(brain.sent, [])
        await relay.keep_offered_skill("preview")
        self.assertTrue(relay.terminal.is_set())
        self.assertEqual(relay.result["accepted_offers"], ["preview"])
        self.assertEqual(brain.sent, [ws_text("input.text.append", {"text": "yes"})])


if __name__ == "__main__":
    unittest.main()
