"""Entrena un paquete: uv run python -m koro.understanding.train buildings CARPETA_DEL_MODELO"""

import sys
from pathlib import Path

from ..packs import PACKS_DIR, load_pack
from . import CLASSIFIER_FILE, Classifier, load_examples
from .onnx import OnnxEmbedder


def main(pack_id: str, model: str) -> None:
    folder = PACKS_DIR / pack_id
    pack = load_pack(folder)
    examples = load_examples(folder, pack)
    Classifier.train(pack, examples, OnnxEmbedder(Path(model))).save(folder / CLASSIFIER_FILE)
    print(f"{pack_id}: entrenado con {len(examples)} frases")


if __name__ == "__main__":
    main(*sys.argv[1:])
