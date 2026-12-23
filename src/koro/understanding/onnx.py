"""Embeddings multilingües en CPU con ONNX Runtime."""

from collections.abc import Sequence
from pathlib import Path

import numpy as np
import onnxruntime as ort
from sentencepiece import SentencePieceProcessor

from .classifier import Matrix

MAX_TOKENS = 64
START, PAD, END, UNKNOWN = 0, 1, 2, 3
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
        # Da los mismos números que tokenizer.json y ocupa unos 300 MB menos.
        self._pieces = SentencePieceProcessor(model_file=str(folder / "sentencepiece.bpe.model"))
        self._prefix = prefix

    def __call__(self, texts: Sequence[str]) -> Matrix:
        parts = [self._batch(texts[i : i + BATCH]) for i in range(0, len(texts), BATCH)]
        return np.concatenate(parts)

    def _batch(self, texts: Sequence[str]) -> Matrix:
        tokens = [self._tokens(self._prefix + text) for text in texts]
        longest = max(map(len, tokens))
        ids = np.array([row + [PAD] * (longest - len(row)) for row in tokens], dtype=np.int64)
        mask = (ids != PAD).astype(np.int64)
        feed = {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)}
        output = self._session.run(None, {k: v for k, v in feed.items() if k in self._inputs})[0]
        weights = mask[:, :, None].astype(np.float64)
        mean = (np.asarray(output) * weights).sum(axis=1) / weights.sum(axis=1)
        return np.asarray(mean / np.linalg.norm(mean, axis=1, keepdims=True), dtype=np.float64)

    def _tokens(self, text: str) -> list[int]:
        # El modelo numera las piezas una posición más allá que SentencePiece.
        pieces = [piece + 1 if piece else UNKNOWN for piece in self._pieces.encode(text)]
        return [START, *pieces[: MAX_TOKENS - 2], END]
