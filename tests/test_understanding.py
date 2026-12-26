import shutil
from pathlib import Path

import pytest

from koro.contracts import Pack
from koro.packs import PACKS_DIR, PackError, load_pack, read_yaml
from koro.understanding import (
    CLASSIFIER_FILE,
    Classifier,
    char_ngrams,
    fingerprint,
    load_examples,
)

BUILDINGS = PACKS_DIR / "buildings"


@pytest.fixture(scope="module")
def pack() -> Pack:
    return load_pack(BUILDINGS)


@pytest.fixture(scope="module")
def classifier(pack: Pack) -> Classifier:
    return Classifier.train(pack, load_examples(BUILDINGS, pack), char_ngrams)


@pytest.mark.parametrize(
    ("said", "leaf", "urgency"),
    [
        ("hay una gotera en el cuarto", "ceiling_leak", "urgent"),
        ("there's no hot water", "no_hot_water", "routine"),
        ("I smell gas in the kitchen", "gas_smell", "emergency"),
    ],
)
def test_reads_what_it_learned(classifier: Classifier, said: str, leaf: str, urgency: str) -> None:
    reading = classifier.read(said)
    assert reading.branch is not None
    assert (reading.branch.subtype, reading.urgency) == (leaf, urgency)


def test_outside_the_tree_has_no_branch(classifier: Classifier) -> None:
    reading = classifier.read("quiero pagar el alquiler")
    assert reading.branch is None and reading.urgency is None


def test_danger_is_a_probability(classifier: Classifier) -> None:
    calm, danger = classifier.read("quiero pagar el alquiler"), classifier.read("huele a gas")
    assert 0 <= calm.danger < danger.danger <= 1
    assert sum(classifier.probabilities(["hola"])[0].values()) == pytest.approx(1)


def test_saved_classifier_reads_the_same(
    pack: Pack, classifier: Classifier, tmp_path: Path
) -> None:
    classifier.save(tmp_path / "saved.npz")
    again = Classifier.load(pack, tmp_path / "saved.npz", char_ngrams)
    said = ["huele a gas", "there's no hot water"]
    for before, after in zip(
        classifier.probabilities(said), again.probabilities(said), strict=True
    ):
        assert after == pytest.approx(before, abs=1e-5)


@pytest.mark.parametrize("name", ["buildings", "roadside"])
def test_packed_classifier_is_up_to_date(name: str) -> None:
    """Si falla, hay que volver a entrenar: specs/understanding.md."""
    folder = PACKS_DIR / name
    pack = load_pack(folder)
    packed = Classifier.load(pack, folder / CLASSIFIER_FILE, char_ngrams).weights
    assert packed.examples == fingerprint(load_examples(folder, pack))


def test_exam_phrases_are_not_in_training(pack: Pack) -> None:
    seen = {text.lower() for text, _ in load_examples(BUILDINGS, pack)}
    bench = Path(__file__).parents[1] / "bench/text"
    for name in ("safety_unseen.yaml", "safety_unseen_2.yaml", "leaves_unseen.yaml"):
        for by_language in read_yaml(bench / name).values():
            for texts in by_language.values():
                assert not seen & {text.lower() for text in texts}
    generated = read_yaml(bench / "generated_unseen.yaml")
    for by_language in (generated["calm"], *generated["leaves"].values()):
        for texts in by_language.values():
            assert not seen & {text.lower() for text in texts}


def test_generated_examples_are_added_once(pack: Pack, tmp_path: Path) -> None:
    shutil.copy(BUILDINGS / "examples.yaml", tmp_path)
    written = load_examples(tmp_path, pack)
    extra = tmp_path / "examples_generated.yaml"
    extra.write_text(
        "no_heat:\n  en:\n    - my place is an icebox\n    - my place is an icebox\n",
        encoding="utf-8",
    )
    assert load_examples(tmp_path, pack) == [*written, ("my place is an icebox", "no_heat")]

    extra.write_text("no_heet:\n  en:\n    - my place is an icebox\n", encoding="utf-8")
    with pytest.raises(PackError, match=r"examples_generated\.yaml: no existe la hoja no_heet"):
        load_examples(tmp_path, pack)


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("\nno_heat:", "\nno_heet:", "no existe la hoja no_heet"),
        ("\nno_heat:\n  es:", "\nno_heat:\n  fr:", "no_heat: sin ejemplos en es"),
    ],
)
def test_bad_examples_are_named(
    pack: Pack, tmp_path: Path, old: str, new: str, message: str
) -> None:
    shutil.copy(BUILDINGS / "examples.yaml", tmp_path)
    path = tmp_path / "examples.yaml"
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new, 1), encoding="utf-8")
    with pytest.raises(PackError, match=message):
        load_examples(tmp_path, pack)


def test_a_pack_without_urgent_leaves_still_reads(pack: Pack) -> None:
    tree = [
        category.model_copy(update={"leaves": calm})
        for category in pack.tree
        if (calm := [leaf for leaf in category.leaves if leaf.urgency == "routine"])
    ]
    calm_pack = pack.model_copy(update={"tree": tree})
    kept = {leaf.id for category in tree for leaf in category.leaves} | {"none"}
    examples = [item for item in load_examples(BUILDINGS, pack) if item[1] in kept]
    reading = Classifier.train(calm_pack, examples, char_ngrams).read("no hay agua caliente")
    assert reading.urgency == "routine"
