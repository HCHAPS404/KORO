"""Descarga MiniLM al construir el servidor: uv run python -m koro.runtime.fetch_model CARPETA

Es el modelo con que se entrenó `classifier.npz`: specs/understanding.md.
"""

import shutil
import sys
from pathlib import Path
from urllib.request import urlopen

REPO = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
REVISION = "e8f8c211226b894fcb81acc59f3b34ba3efd5f42"
FILES = {
    "model.onnx": "onnx/model_quint8_avx2.onnx",
    "sentencepiece.bpe.model": "sentencepiece.bpe.model",
}


def fetch(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name, source in FILES.items():
        target = folder / name
        if target.exists():
            continue
        partial = target.with_suffix(".partial")
        url = f"https://huggingface.co/{REPO}/resolve/{REVISION}/{source}"
        with urlopen(url, timeout=60) as reply, partial.open("wb") as file:
            shutil.copyfileobj(reply, file)
        partial.rename(target)


if __name__ == "__main__":
    fetch(Path(sys.argv[1]))
