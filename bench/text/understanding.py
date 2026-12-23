"""Mide el clasificador con frases que no vio: uv run python bench/text/understanding.py"""

import time
from pathlib import Path

import numpy as np

from koro.packs import PACKS_DIR, load_pack, read_yaml, safety_triggers
from koro.understanding import NONE, Classifier, Embedder, char_ngrams, load_examples

HERE = Path(__file__).parent
FOLDER = PACKS_DIR / "buildings"


def report(name: str, embed: Embedder) -> None:
    pack = load_pack(FOLDER)
    model = Classifier.train(pack, load_examples(FOLDER, pack), embed)
    safety = read_yaml(HERE / "safety_unseen.yaml")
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

    def flat(kind: str) -> list[tuple[str, str]]:
        return [(t, lang) for lang, texts in safety[kind].items() for t in texts]

    danger = flat("danger")
    calm = flat("everyday") + [(text, lang) for text, _, lang in cases]
    phrase = [bool(safety_triggers(pack, lang, t)) for t, lang in danger]
    calm_phrase = [bool(safety_triggers(pack, lang, t)) for t, lang in calm]
    p_danger = [model.read(t).danger for t, _ in danger]
    p_calm = [model.read(t).danger for t, _ in calm]
    print("umbral  peligros solo clasificador / con frases   falsas alarmas")
    for limit in (0.1, 0.2, 0.3, 0.4, 0.5):
        alone = sum(p >= limit for p in p_danger)
        both = sum(p >= limit or f for p, f in zip(p_danger, phrase, strict=True))
        false = sum(p >= limit or f for p, f in zip(p_calm, calm_phrase, strict=True))
        print(f"  {limit}   {alone}/{len(danger)}   {both}/{len(danger)}   {false}/{len(calm)}")
    lost = [t for (t, _), p, f in zip(danger, p_danger, phrase, strict=True) if p < 0.3 and not f]
    print("se escapan con 0.3:", *lost, sep="\n   ")

    spent = []
    for text, _ in (danger + calm) * 3:
        start = time.perf_counter()
        model.read(text)
        spent.append((time.perf_counter() - start) * 1000)
    print(f"ms por frase: mediana {np.median(spent):.1f}, p95 {np.percentile(spent, 95):.1f}")


if __name__ == "__main__":
    report("Base: pedazos de palabra", char_ngrams)
