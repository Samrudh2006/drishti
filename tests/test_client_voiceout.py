"""The client's side of a reply: it takes the audio, it can be paused, it resumes.

The brain has streamed a reply to the client as media kind 3 all along and the client
threw every media frame away, so there was nothing to hold and the stop had nowhere to
land. A stop is a pause here: what the client already holds is played when the next
reply starts, and what it never received was never synthesized, which these tests do
not pretend otherwise.
"""

from __future__ import annotations

import struct

from drishti.client.app import FRAME_HEADER, Client
from drishti.client.voiceout import VOICE_KIND, VOICE_START, VOICE_STOP, RecordingSink, VoiceOut


def block(n: int = 960) -> bytes:
    return b"\x01\x00" * (n // 2)


def test_a_reply_reaches_the_sink_in_order() -> None:
    sink = RecordingSink()
    voice = VoiceOut(sink)
    voice.receive(VOICE_START, b"")
    voice.receive(VOICE_KIND, block(10))
    voice.receive(VOICE_KIND, block(20))
    assert [len(b) for b in sink.blocks] == [10, 20]
    assert voice.received == 30 and voice.lost == 0


def test_a_stop_pauses_the_sink_and_holds_what_arrives() -> None:
    sink = RecordingSink()
    voice = VoiceOut(sink)
    voice.receive(VOICE_START, b"")
    voice.receive(VOICE_KIND, block(10))
    voice.receive(VOICE_STOP, b"")
    assert sink.pauses == 1, "the sink was not told to pause"
    voice.receive(VOICE_KIND, block(30))
    assert len(sink.blocks) == 1, "audio arrived during the pause and was played anyway"
    assert voice.held_bytes == 30, "the block that arrived during the pause was not held"


def test_the_next_start_plays_what_was_held_before_the_new_audio() -> None:
    sink = RecordingSink()
    voice = VoiceOut(sink)
    voice.receive(VOICE_KIND, block(10))
    voice.receive(VOICE_STOP, b"")
    voice.receive(VOICE_KIND, block(20))
    voice.receive(VOICE_KIND, block(30))
    voice.receive(VOICE_START, b"")
    voice.receive(VOICE_KIND, block(40))
    assert [len(b) for b in sink.blocks] == [10, 20, 30, 40]
    assert sink.resumes == 1
    assert voice.resumed_blocks == 2
    assert voice.held_bytes == 0


def test_the_held_queue_is_bounded_and_says_what_it_lost() -> None:
    sink = RecordingSink()
    voice = VoiceOut(sink, max_held=64)
    voice.receive(VOICE_STOP, b"")
    voice.receive(VOICE_KIND, block(50))
    voice.receive(VOICE_KIND, block(50))
    assert voice.held_bytes == 64
    assert voice.lost == 36, "the part that did not fit was not counted"
    voice.receive(VOICE_START, b"")
    assert sum(len(b) for b in sink.blocks) == 64, "what was held did not come back whole"


def test_the_client_routes_a_media_frame_by_its_kind() -> None:
    """`Client._voice_frame` is the door: bytes on the wire become a kind and a payload."""

    class Bare:
        voice = VoiceOut(RecordingSink())

    frame = struct.pack(FRAME_HEADER, VOICE_STOP, 1.0, 7)
    Client._voice_frame(Bare(), frame)
    assert Bare.voice.paused is True

    frame = struct.pack(FRAME_HEADER, VOICE_KIND, 2.0, 8) + block(12)
    Client._voice_frame(Bare(), frame)
    assert Bare.voice.held_bytes == 12, "a paused client played a block instead of holding it"

    Client._voice_frame(Bare(), struct.pack(FRAME_HEADER, VOICE_START, 3.0, 9))
    assert [len(b) for b in Bare.voice.sink.blocks] == [12]

    Client._voice_frame(Bare(), b"not a frame")  # must not raise on rubbish
