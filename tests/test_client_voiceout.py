"""The client's side of a reply: it takes the audio, it can be stopped, it resumes.

The brain has streamed a reply to the client as media kind 3 all along and the
client threw every media frame away, so there was nothing to stop and the stop had
nowhere to land. These tests are the queue and the two words about it, without a
speaker: what arrives before a stop is played, what is in flight at the stop is
dropped, and the next reply plays again.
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
    assert voice.received == 30 and voice.dropped == 0


def test_a_stop_drops_what_is_in_flight_and_tells_the_sink_to_stop() -> None:
    sink = RecordingSink()
    voice = VoiceOut(sink)
    voice.receive(VOICE_START, b"")
    voice.receive(VOICE_KIND, block(10))
    voice.receive(VOICE_STOP, b"")
    assert sink.stops == 1, "the sink was not told to stop"
    voice.receive(VOICE_KIND, block(30))
    assert len(sink.blocks) == 1, "audio arrived after the stop and was played anyway"
    assert voice.dropped == 30


def test_the_next_reply_plays_again_after_a_stop() -> None:
    sink = RecordingSink()
    voice = VoiceOut(sink)
    voice.receive(VOICE_STOP, b"")
    voice.receive(VOICE_KIND, block(10))
    assert sink.blocks == [], "a stopped client played a block before the brain restarted"
    voice.receive(VOICE_START, b"")
    voice.receive(VOICE_KIND, block(20))
    assert [len(b) for b in sink.blocks] == [20]


def test_a_block_longer_than_the_bound_is_cut_not_queued_whole() -> None:
    sink = RecordingSink()
    voice = VoiceOut(sink, max_block=64)
    voice.receive(VOICE_KIND, block(200))
    assert len(sink.blocks[0]) == 64
    assert voice.received == 200


def test_the_client_routes_a_media_frame_by_its_kind() -> None:
    """`Client._voice_frame` is the door: bytes on the wire become a kind and a payload."""

    class Bare:
        voice = VoiceOut(RecordingSink())

    frame = struct.pack(FRAME_HEADER, VOICE_STOP, 1.0, 7)
    Client._voice_frame(Bare(), frame)
    assert Bare.voice.stopped is True

    frame = struct.pack(FRAME_HEADER, VOICE_KIND, 2.0, 8) + block(12)
    Bare.voice.receive(VOICE_START, b"")
    Client._voice_frame(Bare(), frame)
    assert [len(b) for b in Bare.voice.sink.blocks] == [12]

    Client._voice_frame(Bare(), b"not a frame")  # must not raise on rubbish
