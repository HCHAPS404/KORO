"""Embeddings multilingües en CPU con ONNX Runtime."""

from collections.abc import Sequence
from pathlib import Path

import numpy as np
import onnxruntime as ort
from tokenizers import Padding, Tokenizer, Truncation

from .classifier import Matrix

MAX_TOKENS = 64
BATCH = 32


class OnnxEmbedder:
    """Promedia los tokens de cada frase y normaliza."""

    def __init__(self, folder: Path, prefix: str = "", threads: int = 1) -> None:
        options = ort.SessionOptions()
        options.intra_op_num_threads = threads
        self._session = ort.InferenceSession(
            str(folder / "model.onnx"), options, providers=["CPUExecutionProvider"]
        )
        self._inputs = {item.name for item in self._session.get_inputs()}
        tokenizer = Tokenizer.from_file(folder / "tokenizer.json")
        tokenizer.truncation = Truncation(MAX_TOKENS)
        tokenizer.padding = Padding(pad_id=1, pad_token="<pad>")
        self._tokenizer = tokenizer.compile()
        self._prefix = prefix

    def __call__(self, texts: Sequence[str]) -> Matrix:
        parts = [self._batch(texts[i : i + BATCH]) for i in range(0, len(texts), BATCH)]
        return np.concatenate(parts)

    def _batch(self, texts: Sequence[str]) -> Matrix:
        tokens = self._tokenizer.encode_batch([self._prefix + text for text in texts])
        ids = np.array([item.ids for item in tokens], dtype=np.int64)
        mask = np.array([item.attention_mask for item in tokens], dtype=np.int64)
        feed = {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)}
        output = self._session.run(None, {k: v for k, v in feed.items() if k in self._inputs})[0]
        weights = mask[:, :, None].astype(np.float64)
        mean = (np.asarray(output) * weights).sum(axis=1) / weights.sum(axis=1)
        return np.asarray(mean / np.linalg.norm(mean, axis=1, keepdims=True), dtype=np.float64)
