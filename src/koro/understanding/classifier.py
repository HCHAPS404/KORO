"""Regresión logística sobre embeddings, con confianza calibrada.

scikit-learn solo se carga al entrenar: el servidor usa los pesos guardados.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Self

import numpy as np
from numpy.typing import NDArray

from ..contracts import Branch, Pack
from ..contracts.common import Urgency
from .examples import NONE

type Matrix = NDArray[np.float64]
type Embedder = Callable[[Sequence[str]], Matrix]

URGENT_TIE = 0.7
"""Una hoja urgente gana si llega a esta fracción de la mejor no urgente."""


@dataclass(frozen=True)
class Reading:
    branch: Branch | None
    """None si no encaja en ninguna hoja."""
    urgency: Urgency | None
    danger: float
    """Probabilidad de que sea alguna hoja de peligro."""


def char_ngrams(texts: Sequence[str]) -> Matrix:
    """Base sin modelo: pedazos de palabra de 2 a 4 letras."""
    from sklearn.feature_extraction.text import HashingVectorizer

    vectorizer = HashingVectorizer(
        analyzer="char_wb", ngram_range=(2, 4), n_features=2**10, strip_accents="unicode"
    )
    return np.asarray(vectorizer.transform(texts).toarray(), dtype=np.float64)


def _softmax(logits: Matrix) -> Matrix:
    exp = np.exp(logits - logits.max(axis=1, keepdims=True))
    return np.asarray(exp / exp.sum(axis=1, keepdims=True), dtype=np.float64)


def _temperature(logits: Matrix, truth: NDArray[np.intp]) -> float:
    """Divisor que hace que la confianza se parezca al acierto real."""
    rows = np.arange(len(truth))
    grid = np.geomspace(0.05, 5, 60)
    losses = [-np.log(_softmax(logits / t)[rows, truth] + 1e-12).mean() for t in grid]
    return float(grid[int(np.argmin(losses))])


def fingerprint(examples: Sequence[tuple[str, str]]) -> str:
    """Cambia si cambia algún ejemplo: así se nota un clasificador viejo."""
    return sha256(repr(sorted(examples)).encode()).hexdigest()


@dataclass(frozen=True)
class Weights:
    labels: list[str]
    coef: Matrix
    bias: Matrix
    """Ya divididos por la temperatura de la calibración."""
    examples: str
    """Huella de los ejemplos con que se entrenó."""


class Classifier:
    def __init__(self, pack: Pack, embed: Embedder, weights: Weights) -> None:
        self._embed = embed
        self.weights = weights
        self._labels = weights.labels
        category = {leaf.id: c.id for c in pack.tree for leaf in c.leaves}
        urgency: dict[str, Urgency] = {
            leaf.id: leaf.urgency for c in pack.tree for leaf in c.leaves
        }
        self._category, self._urgency = category, urgency

    @classmethod
    def train(cls, pack: Pack, examples: Sequence[tuple[str, str]], embed: Embedder) -> Self:
        from sklearn.linear_model import LogisticRegression
        from sklearn.model_selection import StratifiedKFold, cross_val_predict
        from threadpoolctl import threadpool_limits

        texts, labels = zip(*examples, strict=True)
        features = embed(texts)
        model = LogisticRegression(alpha=0.1, max_iter=2000)
        folds = StratifiedKFold(n_splits=5, shuffle=True, random_state=0)
        # La calibración usa frases que cada modelo parcial no vio.
        # Un hilo: con varios procesos a la vez, los hilos se estorban y tarda minutos.
        with threadpool_limits(1):
            unseen = cross_val_predict(
                model, features, labels, cv=folds, method="decision_function"
            )
            model.fit(features, labels)
        truth = np.searchsorted(model.classes_, labels)
        temperature = _temperature(np.asarray(unseen), truth)
        weights = Weights(
            labels=[str(label) for label in model.classes_],
            coef=np.asarray(model.coef_ / temperature, dtype=np.float64),
            bias=np.asarray(model.intercept_ / temperature, dtype=np.float64),
            examples=fingerprint(examples),
        )
        return cls(pack, embed, weights)

    def save(self, path: Path) -> None:
        w = self.weights
        np.savez_compressed(
            path,
            labels=np.array(w.labels),
            coef=w.coef.astype(np.float32),
            bias=w.bias.astype(np.float32),
            examples=np.array(w.examples),
        )

    @classmethod
    def load(cls, pack: Pack, path: Path, embed: Embedder) -> Self:
        with np.load(path, allow_pickle=False) as data:
            weights = Weights(
                labels=[str(label) for label in data["labels"]],
                coef=data["coef"].astype(np.float64),
                bias=data["bias"].astype(np.float64),
                examples=str(data["examples"]),
            )
        return cls(pack, embed, weights)

    def probabilities(self, texts: Sequence[str]) -> list[dict[str, float]]:
        logits = self._embed(texts) @ self.weights.coef.T + self.weights.bias
        return [dict(zip(self._labels, map(float, row), strict=True)) for row in _softmax(logits)]

    def read(self, text: str) -> Reading:
        chances = self.probabilities([text])[0]
        danger = sum(p for leaf, p in chances.items() if self._urgency.get(leaf) == "emergency")
        best = max(chances, key=chances.__getitem__)
        if self._urgency.get(best) in ("routine", None):
            urgent = {
                k: p for k, p in chances.items() if self._urgency.get(k) not in ("routine", None)
            }
            rival = max(urgent, key=urgent.__getitem__, default=best)
            if chances[rival] >= URGENT_TIE * chances[best]:
                best = rival
        if best == NONE:
            return Reading(None, None, danger)
        branch = Branch(category=self._category[best], subtype=best, confidence=chances[best])
        return Reading(branch, self._urgency[best], danger)
