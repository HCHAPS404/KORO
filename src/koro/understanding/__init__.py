"""Ubica una frase en el árbol del paquete. Diseño: specs/understanding.md."""

from .classifier import Classifier, Embedder, Reading, char_ngrams
from .examples import NONE, load_examples

__all__ = ["NONE", "Classifier", "Embedder", "Reading", "char_ngrams", "load_examples"]
