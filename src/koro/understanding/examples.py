"""examples.yaml: cómo dice cada cosa quien llama."""

from pathlib import Path
from typing import get_args

from pydantic import RootModel, ValidationError

from ..contracts import Pack
from ..contracts.common import Language, NonEmpty
from ..packs import PackError, read_language, read_yaml

NONE = "none"
"""Etiqueta de lo que no encaja en ninguna hoja."""


class _Examples(RootModel[dict[str, dict[Language, list[NonEmpty]]]]):
    pass


def load_examples(folder: Path, pack: Pack) -> list[tuple[str, str]]:
    """Pares (frase, hoja), de examples.yaml y, si existe, examples_generated.yaml.

    El primero, escrito a mano, debe cubrir cada hoja en cada idioma del paquete. Los idiomas de
    `languages/` cuentan aunque no se anuncien: el clasificador se entrena con todos.
    """
    labels = {leaf.id for category in pack.tree for leaf in category.leaves} | {NONE}
    written = _read(folder / "examples.yaml", labels)
    for language in get_args(Language.__value__):
        if added := read_language(folder, language):
            if unknown := sorted(added.examples.keys() - labels):
                raise PackError(f"{language}: no existen las hojas {', '.join(unknown)}")
            for label, texts in added.examples.items():
                written.setdefault(label, {})[language] = list(texts)
    missing = [
        f"{label}: sin ejemplos en {language}"
        for label in sorted(labels)
        for language in pack.manifest.languages
        if not written.get(label, {}).get(language)
    ]
    if missing:
        raise PackError("examples.yaml: " + "; ".join(missing))

    generated = folder / "examples_generated.yaml"
    files = [written, _read(generated, labels)] if generated.exists() else [written]
    pairs = [
        (text, label)
        for examples in files
        for label, by_language in examples.items()
        for texts in by_language.values()
        for text in texts
    ]
    return list(dict.fromkeys(pairs))


def _read(path: Path, labels: set[str]) -> dict[str, dict[Language, list[str]]]:
    try:
        examples = _Examples.model_validate(read_yaml(path)).root
    except ValidationError as error:
        raise PackError(f"{path.name}: {error}") from error
    unknown = [f"no existe la hoja {label}" for label in sorted(examples.keys() - labels)]
    if unknown:
        raise PackError(f"{path.name}: " + "; ".join(unknown))
    return examples
