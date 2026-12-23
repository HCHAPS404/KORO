"""Mide el clasificador con frases que no vio: uv run python bench/text/understanding.py"""

import argparse
import json
import time
from pathlib import Path

import numpy as np

from koro.contracts import Pack
from koro.packs import PACKS_DIR, load_pack, read_yaml, safety_triggers
from koro.understanding import NONE, Classifier, Embedder, char_ngrams, load_examples
from koro.understanding.onnx import OnnxEmbedder

HERE = Path(__file__).parent
FOLDER = PACKS_DIR / "buildings"


def danger_exam(pack: Pack, model: Classifier, file: str, more: list[tuple[str, str]]) -> None:
    exam = read_yaml(HERE / file)
    danger = [(text, lang) for lang, texts in exam["danger"].items() for text in texts]
    calm = [(text, lang) for lang, texts in exam["everyday"].items() for text in texts] + more
    chance = {text: model.read(text).danger for text, _ in danger + calm}
    phrase = {text: bool(safety_triggers(pack, lang, text)) for text, lang in danger + calm}
    print(f"{file}: solo frases {sum(phrase[t] for t, _ in danger)}/{len(danger)}")
    print("  umbral  peligros solo clasificador / con frases   falsas alarmas")
    for limit in (0.1, 0.2, 0.3, 0.4, 0.5):
        alone = sum(chance[t] >= limit for t, _ in danger)
        both = sum(chance[t] >= limit or phrase[t] for t, _ in danger)
        false = sum(chance[t] >= limit or phrase[t] for t, _ in calm)
        print(f"  {limit}   {alone}/{len(danger)}   {both}/{len(danger)}   {false}/{len(calm)}")
    for text, _ in danger:
        if chance[text] < 0.5 and not phrase[text]:
            print(f"   se escapa ({chance[text]:.2f}): {text}")
    for text, _ in calm:
        if chance[text] >= 0.5 or phrase[text]:
            print(f"   falsa ({chance[text]:.2f}): {text}")


def report(name: str, embed: Embedder) -> None:
    pack = load_pack(FOLDER)
    model = Classifier.train(pack, load_examples(FOLDER, pack), embed)
    leaves = read_yaml(HERE / "leaves_unseen.yaml")

    cases = [(t, leaf, lang) for leaf, d in leaves.items() for lang, ts in d.items() for t in ts]
    reads = [model.read(text) for text, _, _ in cases]
    got = [r.branch.subtype if r.branch else NONE for r in reads]
    hits = [g == leaf for g, (_, leaf, _) in zip(got, cases, strict=True)]
    print(f"\n{name}\nhoja correcta: {sum(hits)}/{len(hits)}", end="")
    for lang in pack.manifest.languages:
        mine = [h for h, case in zip(hits, cases, strict=True) if case[2] == lang]
        print(f"  {lang} {sum(mine)}/{len(mine)}", end="")
    print()
    for (text, leaf, _), g, r in zip(cases, got, reads, strict=True):
        if g != leaf:
            print(f"   {leaf} -> {g} ({r.branch.confidence if r.branch else 0:.2f}): {text}")

    calm_calls = [(text, lang) for text, _, lang in cases]
    danger_exam(pack, model, "safety_unseen.yaml", calm_calls)
    danger_exam(pack, model, "safety_unseen_2.yaml", [])

    spent = []
    for text, _ in calm_calls * 5:
        start = time.perf_counter()
        model.read(text)
        spent.append((time.perf_counter() - start) * 1000)
    print(f"ms por frase: mediana {np.median(spent):.1f}, p95 {np.percentile(spent, 95):.1f}")


def every_text() -> list[str]:
    pack = load_pack(FOLDER)
    texts = [text for text, _ in load_examples(FOLDER, pack)]
    for name in ("safety_unseen.yaml", "safety_unseen_2.yaml", "leaves_unseen.yaml"):
        for by_language in read_yaml(HERE / name).values():
            texts += [text for some in by_language.values() for text in some]
    return texts


def lookup(path: Path) -> Embedder:
    """Vectores ya calculados fuera, como los de modal_embed.py."""
    vectors = json.loads(path.read_text("utf-8"))
    return lambda texts: np.array([vectors[text] for text in texts])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, help="carpeta con model.onnx y tokenizer.json")
    parser.add_argument("--prefix", default="", help="e5 necesita 'query: '")
    parser.add_argument("--vectors", type=Path, help="JSON de modal_embed.py")
    parser.add_argument("--export", type=Path, help="solo guarda los textos en este JSON")
    args = parser.parse_args()
    if args.export:
        args.export.write_text(json.dumps(every_text()), "utf-8")
    elif args.vectors:
        report(args.vectors.stem, lookup(args.vectors))
    elif args.model:
        report(args.model.name, OnnxEmbedder(args.model, args.prefix))
    else:
        report("Base: pedazos de palabra", char_ngrams)


if __name__ == "__main__":
    main()
