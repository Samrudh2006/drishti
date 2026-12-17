"""Read a 16 kHz mono WAV (PCM 16-bit or IEEE float 32-bit) into float32 numpy."""
import struct
import numpy as np

def read(path):
    raw = open(path, "rb").read()
    assert raw[:4] == b"RIFF" and raw[8:12] == b"WAVE", path
    i = raw.find(b"fmt ")
    tag, ch, rate, _b, _a, bits = struct.unpack("<HHIIHH", raw[i + 8:i + 24])
    j = raw.find(b"data")
    size = struct.unpack("<I", raw[j + 4:j + 8])[0]
    body = raw[j + 8:j + 8 + size]
    assert ch == 1 and rate == 16000, (ch, rate)
    if tag == 3 and bits == 32:
        wave = np.frombuffer(body, dtype="<f4").astype(np.float32)
    elif tag == 1 and bits == 16:
        wave = np.frombuffer(body, dtype="<i2").astype(np.float32) / 32768
    else:
        raise SystemExit(f"{path}: unsupported wav tag={tag} bits={bits}")
    return wave
