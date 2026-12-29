"""Ubica una frase en el árbol del paquete. Diseño: specs/understanding.md."""

from .classifier import Classifier, Embedder, Reading, char_ngrams, fingerprint
from .examples import NONE, load_examples
from .notes import NoteTaker
from .reader import Heard, Reader, next_branch, reading_notes

CLASSIFIER_FILE = "classifier.npz"

__all__ = [
    "CLASSIFIER_FILE",
    "NONE",
    "Classifier",
    "Embedder",
    "Heard",
    "NoteTaker",
    "Reader",
    "Reading",
    "char_ngrams",
    "fingerprint",
    "load_examples",
    "next_branch",
    "reading_notes",
]
