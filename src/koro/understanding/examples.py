"""examples.yaml: cómo dice cada cosa quien llama."""

from pathlib import Path

from pydantic import RootModel, ValidationError

from ..contracts import Pack
from ..contracts.common import Language, NonEmpty
from ..packs import PackError, read_yaml

NONE = "none"
"""Etiqueta de lo que no encaja en ninguna hoja."""


class _Examples(RootModel[dict[str, dict[Language, list[NonEmpty]]]]):
    pass


def load_examples(folder: Path, pack: Pack) -> list[tuple[str, str]]:
    """Pares (frase, hoja). Exige ejemplos de cada hoja en cada idioma del paquete."""
    try:
        examples = _Examples.model_validate(read_yaml(folder / "examples.yaml")).root
    except ValidationError as error:
        raise PackError(f"examples.yaml: {error}") from error

    labels = {leaf.id for category in pack.tree for leaf in category.leaves} | {NONE}
    problems = [f"no existe la hoja {label}" for label in sorted(examples.keys() - labels)]
    problems += [
        f"{label}: sin ejemplos en {language}"
        for label in sorted(labels)
        for language in pack.manifest.languages
        if not examples.get(label, {}).get(language)
    ]
    if problems:
        raise PackError("examples.yaml: " + "; ".join(problems))
    return [
        (text, label)
        for label, by_language in examples.items()
        for texts in by_language.values()
        for text in texts
    ]
