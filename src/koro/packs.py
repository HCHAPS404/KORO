"""Lee packs/<id>/ y lo entrega validado como Pack. Diseño: specs/packs.md."""

import re
import unicodedata
from collections.abc import Hashable, Sequence
from functools import cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import Field, ValidationError

from .contracts import CaseFile, Pack
from .contracts.common import Contract, Language, NonEmpty, Role
from .contracts.pack import Leaf, SpecialistConfig, TemplateField
from .tools.catalog import CATALOG

PACKS_DIR = Path(__file__).resolve().parents[2] / "packs"


class PackError(ValueError):
    """El paquete no se puede usar; el mensaje dice qué corregir."""


class SafetyWords(Contract):
    phrases: list[NonEmpty] = Field(min_length=1)
    say: NonEmpty


class _Loader(yaml.SafeLoader):
    """YAML sin las sorpresas de la versión 1.1.

    Sin esto, el idioma `no` (noruego) se lee como False, `21:30` como 1290 y una
    clave repetida borra la anterior en silencio.
    """

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Hashable, Any]:
        keys = [self.construct_object(key, deep=True) for key, _ in node.value]
        repeated = {str(key) for key in keys if keys.count(key) > 1}
        if repeated:
            raise yaml.constructor.ConstructorError(
                None, None, f"clave repetida: {', '.join(sorted(repeated))}", node.start_mark
            )
        return super().construct_mapping(node, deep=deep)


_PLAIN = {
    "tag:yaml.org,2002:bool": (r"^(?:true|false)$", "tf"),
    "tag:yaml.org,2002:int": (r"^-?(?:0|[1-9]\d*)$", "-0123456789"),
    "tag:yaml.org,2002:float": (r"^-?\d+\.\d+$", "-0123456789"),
    "tag:yaml.org,2002:null": (r"^(?:null|)$", ["n", ""]),
}
_Loader.yaml_implicit_resolvers = {}
for _tag, (_pattern, _first) in _PLAIN.items():
    _Loader.add_implicit_resolver(_tag, re.compile(_pattern), list(_first))


def read_yaml(path: Path) -> Any:
    try:
        return yaml.load(path.read_text(encoding="utf-8"), Loader=_Loader)
    except FileNotFoundError:
        raise PackError(f"falta {path.name}") from None
    except yaml.YAMLError as error:
        raise PackError(f"{path.name}: {error}") from error


def load_pack(folder: Path, also: Sequence[Language] = ()) -> Pack:
    """`also`: idiomas que el paquete aún no anuncia, para medirlos. En una llamada va vacío."""
    try:
        manifest = read_yaml(folder / "pack.yaml")
        manifest["languages"] = list(dict.fromkeys([*manifest["languages"], *also]))
        safety, voices = read_yaml(folder / "safety.yaml"), read_yaml(folder / "voices.yaml")
        for language in manifest["languages"]:
            _add_language(safety, voices, folder, language)
        pack = Pack.model_validate(
            {
                "manifest": manifest,
                "tree": read_yaml(folder / "tree.yaml"),
                "templates": [read_yaml(path) for path in sorted(folder.glob("templates/*.yaml"))],
                "safety": safety,
                "voices": voices,
                "transitions": read_yaml(folder / "transitions.yaml"),
                "scenarios": [read_yaml(path) for path in sorted(folder.glob("scenarios/*.yaml"))],
            }
        )
    except ValidationError as error:
        raise PackError(f"{folder.name}: {error}") from error

    problems = _problems(pack, folder)
    problems += [
        f"{language}: falta que lo revise un hablante nativo"
        for language in pack.manifest.languages
        if language not in also
        and (added := read_language(folder, language))
        and not added.reviewed_by
    ]
    if problems:
        raise PackError(f"{folder.name}: " + "; ".join(problems))
    return pack


class LanguageFile(Contract):
    """`languages/<idioma>.yaml`: lo que un idioma suma a un paquete."""

    reviewed_by: str | None = Field(description="Hablante nativo que lo revisó; null si nadie")
    safety: dict[str, SafetyWords]
    examples: dict[str, list[NonEmpty]]


def read_language(folder: Path, language: Language) -> LanguageFile | None:
    path = folder / "languages" / f"{language}.yaml"
    if not path.is_file():
        return None
    try:
        return LanguageFile.model_validate(read_yaml(path))
    except ValidationError as error:
        raise PackError(f"{folder.name}/{path.name}: {error}") from error


def _add_language(
    safety: list[dict[str, Any]], voices: list[dict[str, Any]], folder: Path, language: Language
) -> None:
    if added := read_language(folder, language):
        known = {trigger["id"] for trigger in safety}
        if unknown := sorted(added.safety.keys() - known):
            raise PackError(f"{folder.name}: {language} nombra peligros que no existen: {unknown}")
        for trigger in safety:
            if words := added.safety.get(trigger["id"]):
                trigger["phrases"][language] = words.phrases
                trigger["say"][language] = words.say
    # Sin voz propia usa la del inglés: el modelo de voz habla los diez idiomas.
    if all(rule["language"] != language for rule in voices):
        voices += [rule | {"language": language} for rule in voices if rule["language"] == "en"]


def _problems(pack: Pack, folder: Path) -> list[str]:
    """Lo que el contrato no puede ver: archivos, idiomas y escenarios contra el árbol."""
    problems: list[str] = []
    manifest = pack.manifest
    if manifest.id != folder.name:
        problems.append(f"el id {manifest.id} no coincide con la carpeta")

    manuals = {path.name for path in folder.glob("manuals/*.md") if path.stat().st_size}
    problems += [
        f"falta el manual {item.manual}"
        for item in manifest.specialists
        if item.manual not in manuals
    ]

    if not (folder / "reading.md").is_file():
        problems.append("falta reading.md")

    problems += [
        f"herramienta desconocida: {tool}"
        for item in manifest.specialists
        for tool in item.tools
        if tool not in CATALOG
    ]

    # Lo verifica recepción antes de pasar la llamada, o quien atiende el caso.
    checkers = [item for item in manifest.specialists if "verificar_pin" in item.tools]
    problems += [
        f"{leaf.id} pide PIN y nadie lo puede verificar"
        for category in pack.tree
        for leaf in category.leaves
        if leaf.needs_pin
        and leaf.urgency != "emergency"
        and not any(
            item.role == "reception" or set(leaf.required_actions) <= set(item.tools)
            for item in checkers
        )
    ]

    for trigger in pack.safety:
        missing = [lang for lang in manifest.languages if not trigger.phrases.get(lang)]
        problems += [f"seguridad {trigger.id}: sin frases en {lang}" for lang in missing]

    # Seguridad conserva la voz que ya está hablando.
    voiced = {(rule.role, rule.language) for rule in pack.voices if rule.situation == "default"}
    problems += [
        f"falta la voz de {item.role} en {lang}"
        for item in manifest.specialists
        for lang in manifest.languages
        if item.role != "safety" and (item.role, lang) not in voiced
    ]

    leaves = {leaf.id: leaf for category in pack.tree for leaf in category.leaves}
    templates = {item.id: {field.name for field in item.fields} for item in pack.templates}
    for scenario in pack.scenarios:
        if scenario.expected_leaf is None:
            continue
        leaf = leaves[scenario.expected_leaf]
        unknown = scenario.expected_fields.keys() - templates[leaf.template]
        problems += [f"{scenario.id}: {leaf.template} no tiene {name}" for name in sorted(unknown)]
        if leaf.urgency == "emergency" and scenario.expected_outcome != "handed_to_human":
            problems.append(f"{scenario.id}: una emergencia termina con una persona")
    return problems


def find_leaf(pack: Pack, case: CaseFile) -> Leaf | None:
    leaf_id = case.branch.subtype if case.branch else None
    return next((leaf for c in pack.tree for leaf in c.leaves if leaf.id == leaf_id), None)


def case_fields(pack: Pack, case: CaseFile) -> list[TemplateField]:
    """Los datos de la hoja del caso, o los generales si aún no tiene."""
    leaf = find_leaf(pack, case)
    wanted = leaf.template if leaf else "generic"
    return next((item.fields for item in pack.templates if item.id == wanted), [])


def field_dangers(pack: Pack, case: CaseFile) -> list[str]:
    """Disparadores que activan los datos: agua cerca de la electricidad es una emergencia.

    El director lo mira después de guardar cada turno, diga lo que diga el modelo.
    """
    return [
        item.danger
        for item in case_fields(pack, case)
        if item.danger and item.name in case.fields and case.fields[item.name].value is True
    ]


def missing_fields(pack: Pack, case: CaseFile) -> list[str]:
    """Lo obligatorio que nadie ha dicho todavía."""
    return [
        item.name
        for item in case_fields(pack, case)
        if item.required and item.name not in case.fields
    ]


def next_specialist(pack: Pack, case: CaseFile, role: Role) -> SpecialistConfig | None:
    """A quién le toca el caso: al que puede hacer todas las acciones de su hoja.

    None si es el mismo especialista, si no hay hoja o si nadie puede con todo.
    """
    leaf = find_leaf(pack, case)
    if leaf is None or not leaf.required_actions:
        return None
    able = [
        item for item in pack.manifest.specialists if set(leaf.required_actions) <= set(item.tools)
    ]
    reachable = {move.to for move in pack.transitions if move.from_role == role}
    if any(item.role == role for item in able):
        return None
    return next((item for item in able if item.role in reachable), None)


MAX_WORDS_BETWEEN = 4
MAX_SIGNS_BETWEEN = 10
_UNSPACED = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff]")


def _normalize(text: str) -> str:
    plain = re.sub(r"['’]s\b", " is", text.lower()).replace("œ", "oe")
    plain = unicodedata.normalize("NFKD", plain)
    plain = "".join(c for c in plain if not unicodedata.combining(c) and c not in "'’")
    return " ".join(re.findall(r"\w+|\*", plain))


@cache
def _compiled(phrase: str) -> re.Pattern[str]:
    """`huel* gas`: palabras en orden, con pocas en medio.

    `*` acepta cualquier final y `_` pide palabras seguidas: `se_cay* techo`. El japonés y el chino
    no separan palabras: ahí cada parte se busca dentro del texto, en orden: `ガス 漏れ`.
    """
    if _UNSPACED.search(phrase):
        parts = [re.escape(_split(word)[0]) for word in phrase.replace("*", "").split()]
        return re.compile(rf".{{0,{MAX_SIGNS_BETWEEN}}}".join(parts))
    words = [r"\w+" if word == "*" else re.escape(word) for word in _split(phrase)]
    words = [word.replace(r"\*", r"\w*").replace("_", " ") for word in words]
    return re.compile(r"\b" + rf"(?: \w+){{0,{MAX_WORDS_BETWEEN}}} ".join(words) + r"\b")


def _split(phrase: str) -> list[str]:
    return [_normalize(word).replace(" ", "") for word in phrase.split()]


def safety_triggers(pack: Pack, language: Language, said: str) -> list[str]:
    """Ids de los peligros que nombra una frase, parcial o completa."""
    text = _normalize(said)
    return [
        trigger.id
        for trigger in pack.safety
        if any(_compiled(phrase).search(text) for phrase in trigger.phrases.get(language, []))
    ]
