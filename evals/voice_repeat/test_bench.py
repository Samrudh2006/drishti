"""Harness checks only. Not Windows or product benchmark results."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import wave

from bench import (FRAME, MODEL, TASK, Turn, click_intent, clip, inspect_prompt,
                   layout_changed, line_hash, observe_model_delta, result_status, score, ws_text)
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

    def test_does_not_credit_ack_or_other_button_activation_as_a_mouse_receipt(self):
        c = {"cmd_id": 2, "line": "press #4", "seen_ms": 105, "element": {"title": "Preview"}}
        r = {"cmd_id": 2, "ok": True, "seen_ms": 113}
        held = score([], [c], [r], 100, 200)
        self.assertFalse(held["completed"])
        self.assertIsNone(held["wrong_click_observed"])
        self.assertEqual(held["unmatched_planned_pointer_downs"], 1)
        actual = [{"kind": "activated", "control": "Preview", "text": "hello", "at_ms": 110, "seq": 3}]
        self.assertTrue(score(actual, [c], [r], 100, 200)["completed"])
        self.assertIsNone(score(actual, [c], [r], 100, 200)["wrong_click_observed"])
        actual.append({"kind": "mouse_down", "control": "Preview", "button": "Left", "at_ms": 109, "seq": 2})
        self.assertFalse(score(actual, [c], [r], 100, 200)["wrong_click_observed"])
        wrong = [*actual, {"kind": "activated", "control": "Clear", "at_ms": 114, "seq": 4}]
        self.assertTrue(score(wrong, [c], [r], 100, 200)["wrong_click_observed"])
        wrong_text = [{**actual[0], "text": "Hello"}]
        self.assertFalse(score(wrong_text, [c], [r], 100, 200)["completed"])
        self.assertIsNone(score([], [c], [{**r, "ok": False}], 100, 200)["wrong_click_observed"])
        self.assertIsNone(score(actual, [], [], None, 200)["completed"])
        self.assertIsNone(score(actual, [], [], 100, 200)["wrong_click_observed"])
        self.assertFalse(score(actual, [], [], 120, 200)["completed"])

    def test_timed_receipts_do_not_cover_other_actions_or_repeated_clicks(self):
        sent = [{"cmd_id": 1, "line": 'type #3 "hello"', "seen_ms": 102, "element": {"title": "Message"}},
                {"cmd_id": 2, "line": "double 12 34", "seen_ms": 108}]
        receipt = {"kind": "mouse_down", "control": "Message", "button": "Left", "at_ms": 104, "seq": 1}
        self.assertEqual(click_intent('focus #2'), 1)
        self.assertEqual(click_intent('click 18 22 right x3'), 3)
        self.assertEqual(click_intent('press Enter'), 0)
        checked = score([receipt], sent, [{"cmd_id": 1, "ok": True, "seen_ms": 105},
                                         {"cmd_id": 99, "ok": True}], 100, 200)
        self.assertEqual(checked["steps_acknowledged_ok"], 1)
        self.assertEqual(checked["unmatched_planned_pointer_downs"], 2)
        self.assertIsNone(checked["wrong_click_observed"])

    def test_observed_learning_requires_prompt_section_persistence_and_completed_response(self):
        lesson = "drishti-voice-bench: click failed once. Do this instead: reread."
        baseline = dict(client_ready=True, skills_before={}, skills_after={}, accepted_offers=[],
                        lesson_before=[], lesson_after=[], planner_calls=[])
        before = {**baseline, "skills_after": {"a": "sha"}, "accepted_offers": ["a"],
                  "lesson_after": [line_hash(lesson)]}
        good = {"skills_presented": ["a"], "learned_line_hashes": [], "completed_generation": True}
        after = {**baseline, "skills_before": {"a": "sha"}, "planner_calls": [good]}
        self.assertIn("delivered the skill", learning([before, after]))
        self.assertNotIn("delivered the skill", learning([baseline, after]))
        self.assertNotIn("delivered the skill", learning([before, {**after, "planner_calls": [
            {**good, "completed_generation": False}]}]))
        bad_lesson = {**good, "skills_presented": [], "learned_line_hashes": [line_hash("other")]}
        lesson_after = {**after, "lesson_before": [line_hash(lesson)], "planner_calls": [bad_lesson]}
        self.assertNotIn("delivered the run-1 lesson", learning([before, lesson_after]))
        lesson_after["planner_calls"] = [{**bad_lesson, "learned_line_hashes": [line_hash(lesson)]}]
        self.assertIn("delivered the run-1 lesson", learning([before, lesson_after]))
        skill = "A skill on this machine covers this task: repeat. Follow its steps."
        detail = f"Task: text\nWhat this machine has learned (its own record: x):\n- {skill}\n- {lesson}\nOther: x\n- {skill}"
        seen = inspect_prompt(json.dumps({"model": MODEL, "messages": [
            {"role": "user", "content": detail, "images": ["img"]}]}))
        self.assertEqual(seen["skills_presented"], ["repeat"])
        self.assertEqual(seen["learned_line_hashes"], [line_hash(skill), line_hash(lesson)])
        self.assertEqual(seen["images"], 1)
        self.assertFalse(seen["completed_generation"])
        reflected = inspect_prompt(json.dumps({"model": MODEL, "messages": [{"role": "user", "content": skill}]}))
        self.assertEqual(reflected["skills_presented"], [])

    def test_model_meter_needs_a_successful_finished_stream_from_pinned_model(self):
        token = json.dumps({"model": MODEL, "message": {"content": "type"}}).encode() + b"\n"
        end = json.dumps({"model": MODEL, "done": True}).encode() + b"\n"
        wrong = json.dumps({"model": "other", "done": True}).encode() + b"\n"
        seen = {"http_status": 403}
        observe_model_delta(seen, token + end, b"")
        self.assertFalse(seen.get("completed_generation"))
        seen["http_status"] = 200
        remainder = observe_model_delta(seen, token + wrong + end[:5], b"")
        self.assertFalse(seen.get("completed_generation"))
        observe_model_delta(seen, end[5:], remainder)
        self.assertTrue(seen.get("completed_generation"))

    def test_overall_result_requires_one_terminal_task_and_real_model_evidence(self):
        pass_row = dict(client_ready=True, completed=True, wrong_click_observed=False,
                        terminal_states=["done"], terminal_task_count=1, evidence_complete=True,
                        planner_calls=[{"completed_generation": True}])
        r = {"move_verified": True, "runs": [pass_row, pass_row]}
        self.assertEqual(result_status(r), "task-passed")
        self.assertEqual(result_status({**r, "runs": [pass_row, {**pass_row, "planner_calls": []}]}), "inconclusive")
        self.assertEqual(result_status({**r, "runs": [pass_row, {**pass_row, "terminal_task_count": 2}]}), "task-failed")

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
                        ws_text("task.updated", {"task_id": 1, "state": "active", "origin": "user", "title": TASK}),
                        ws_text("say", {"text": 'That worked - keep it as a skill called "preview" so it repeats?'}),
                        ws_text("task.updated", {"task_id": 1, "state": "done", "origin": "user", "title": TASK}),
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
