"""Offline, CPU-only adapters to reviewed local ONNX assets; no remote code or actions."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import onnxruntime as ort
from PIL import Image, ImageOps
from tokenizers import Tokenizer

from proposals import proposals


def cpu_session(path: Path):
    cfg = ort.SessionOptions()
    cfg.intra_op_num_threads = 1
    cfg.inter_op_num_threads = 1
    cfg.enable_mem_pattern = False
    return ort.InferenceSession(str(path), sess_options=cfg, providers=["CPUExecutionProvider"])


def pixels(image, size, mean, std, pad):
    if pad:
        image = ImageOps.pad(image, (size, size), method=Image.Resampling.BICUBIC, color=image.getpixel((0, 0)))
    else:
        image = image.resize((size, size), resample=Image.Resampling.BILINEAR)
    a = np.asarray(image, dtype=np.float32) / 255.0
    return ((a - np.array(mean, dtype=np.float32)) / np.array(std, dtype=np.float32)).transpose(2, 0, 1)


def tokens(tokenizer, query):
    trial = tokenizer.encode(query)
    return {
        "input_ids": np.asarray([trial.ids], dtype=np.int64),
        "attention_mask": np.asarray([trial.attention_mask], dtype=np.int64),
    }


class TinyClip:
    """Class-agnostic contour proposals + a small frozen CLIP ranker."""

    def __init__(self, asset_dir):
        self.session = cpu_session(asset_dir / "model_int8.onnx")
        self.tokenizer = Tokenizer.from_file(str(asset_dir / "tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=77)
        self.embeddings = None
        self.options = ort.RunOptions()
        self.options.only_execute_path_to_fetches = True
        self.blank = np.zeros((1, 3, 224, 224), dtype=np.float32)

    def prepare(self, image):
        self.boxes = proposals(image)
        self.embeddings = None
        if self.boxes:
            crops = np.stack(
                [
                    pixels(
                        image.crop(b),
                        224,
                        (0.48145466, 0.4578275, 0.40821073),
                        (0.26862954, 0.26130258, 0.27577711),
                        True,
                    )
                    for b in self.boxes
                ]
            )
            (self.embeddings,) = self.session.run(
                ["image_embeds"], {**tokens(self.tokenizer, "control"), "pixel_values": crops}, run_options=self.options
            )
        return self.boxes

    def locate(self, wording):
        if self.embeddings is None or not self.boxes:
            return None
        (embedding,) = self.session.run(
            ["text_embeds"],
            {**tokens(self.tokenizer, f"A graphical user interface control for {wording}"), "pixel_values": self.blank},
            run_options=self.options,
        )
        similarities = self.embeddings @ embedding[0]
        best = int(np.argmax(similarities))
        second = max((v for i, v in enumerate(similarities) if i != best), default=-1.0)
        # Fixed before checking held-out results. This is not calibrated confidence.
        if similarities[best] < 0.18 or similarities[best] - second < 0.025:
            return None
        return self.boxes[best]


class GoClick:
    """Florence-derived point grounder. Points stay points (represented as one pixel)."""

    def __init__(self, asset_dir):
        self.vision, self.encoder, self.decoder = [
            cpu_session(asset_dir / f"{name}_int8.onnx")
            for name in ("vision_encoder", "encoder_model", "decoder_model")
        ]
        self.tokenizer = Tokenizer.from_file(str(asset_dir / "tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=128)
        self.encoder_inputs = {i.name for i in self.encoder.get_inputs()}
        # The release tokenizer only contains the text vocabulary. The on-device
        # checkpoint emits extra coordinate bins starting at model ID 50269.
        if self.tokenizer.get_vocab_size() != 50265:
            raise RuntimeError("GoClick tokenizer differs from the pinned release")
        self.locations = {50269 + i: i for i in range(1000)}
        self.bos, self.eos = (self.tokenizer.token_to_id(token) for token in ("<s>", "</s>"))
        if self.bos is None or self.eos is None:
            raise RuntimeError("GoClick tokenizer missing sequence constants")

    def prepare(self, image):
        self.size = image.size
        # Use the Android inference adapter's image preprocessing, not the base
        # Florence Hub defaults, which differ from the deployed GoClick adapter.
        tensor = pixels(image, 768, (0.48145466, 0.4578275, 0.40821073), (0.26862954, 0.26130258, 0.27577711), False)[
            None
        ]
        self.features, *_ = self.vision.run(None, {"pixel_values": tensor})
        return []

    def locate(self, wording):
        self.last_score = None
        # Match the public model's native, point-only format. Do not infer target role.
        prompt = (
            f"I want to click {wording}. Please locate the target element I should interact with. "
            "(Output the center coordinates of the target)"
        )
        data = {**tokens(self.tokenizer, prompt), "image_features": self.features}
        hidden, *_ = self.encoder.run(None, {k: v for k, v in data.items() if k in self.encoder_inputs})
        prefix = [self.eos, self.bos]
        coordinates = []
        coordinate_probs = []
        for _ in range(16):
            arr = np.array([prefix], dtype=np.int64)
            logits, *_ = self.decoder.run(None, {"decoder_input_ids": arr, "encoder_hidden_states": hidden})
            picked = int(np.argmax(logits[0, -1]))
            if picked == self.eos:
                break
            prefix.append(picked)
            if picked in self.locations:
                coordinates.append(self.locations[picked])
                raw = logits[0, -1].astype(np.float64)
                coordinate_probs.append(float(1 / np.exp(raw - raw[picked]).sum()))
                if len(coordinates) == 2:
                    self.last_score = min(coordinate_probs)  # Raw decoding score, not calibrated object confidence.
                    x, y = tuple(int((step + 0.5) * size / 1000) for step, size in zip(coordinates, self.size))
                    return (x, y, x + 1, y + 1)
        return None
