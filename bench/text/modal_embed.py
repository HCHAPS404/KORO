"""Embeddings de un modelo grande en Modal, para saber cuánto se pierde con uno pequeño.

modal run bench/text/modal_embed.py --source textos.json --target vectores.json
"""

import json
from pathlib import Path

import modal

MODEL = "BAAI/bge-m3"
image = modal.Image.debian_slim(python_version="3.12").pip_install(
    "sentence-transformers>=3,<6", "torch>=2.4"
)
app = modal.App("koro-embed-bench", image=image)


@app.function(gpu="T4", timeout=600, max_containers=1, retries=0)
def embed(texts: list[str]) -> list[list[float]]:
    from sentence_transformers import SentenceTransformer

    model = SentenceTransformer(MODEL)
    return [list(map(float, row)) for row in model.encode(texts, normalize_embeddings=True)]


@app.local_entrypoint()
def main(source: str, target: str) -> None:
    texts = json.loads(Path(source).read_text("utf-8"))
    vectors = embed.remote(texts)
    Path(target).write_text(json.dumps(dict(zip(texts, vectors, strict=True))), "utf-8")
