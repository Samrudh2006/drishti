"""Voice in, words out, while the user is still talking.

`stream` holds the voice activity detector and the partial/final plumbing; the
model that actually recognises speech is injected, so the user's own models drop
in by config and this layer is testable without audio hardware.
"""

from .stream import (
    FRAME_MS,
    SAMPLE_RATE,
    EnergyVad,
    ScriptedBackend,
    SpeechEvent,
    StreamStats,
    StreamingTranscriber,
    TranscribeBackend,
    Transcript,
    VadConfig,
    join_transcripts,
    rms,
)

__all__ = [
    "FRAME_MS",
    "SAMPLE_RATE",
    "EnergyVad",
    "ScriptedBackend",
    "SpeechEvent",
    "StreamStats",
    "StreamingTranscriber",
    "TranscribeBackend",
    "Transcript",
    "VadConfig",
    "join_transcripts",
    "rms",
]
