"""Lee packs/<id>/ y lo entrega validado como Pack. Diseño: specs/packs.md."""

import re
import unicodedata
from collections.abc import Hashable
from functools import cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from .contracts import CaseFile, Pack
from .contracts.common import Language, Role
from .contracts.pack import Leaf, SpecialistConfig, TemplateField
from .tools.catalog import CATALOG

PACKS_DIR = Path(__file__).resolve().parents[2] / "packs"


class PackError(ValueError):
    """El paquete no se puede usar; el mensaje dice qué corregir."""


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


def load_pack(folder: Path) -> Pack:
    try:
        pack = Pack.model_validate(
            {
                "manifest": read_yaml(folder / "pack.yaml"),
                "tree": read_yaml(folder / "tree.yaml"),
                "templates": [read_yaml(path) for path in sorted(folder.glob("templates/*.yaml"))],
                "safety": read_yaml(folder / "safety.yaml"),
                "voices": read_yaml(folder / "voices.yaml"),
                "transitions": read_yaml(folder / "transitions.yaml"),
                "scenarios": [read_yaml(path) for path in sorted(folder.glob("scenarios/*.yaml"))],
            }
        )
    except ValidationError as error:
        raise PackError(f"{folder.name}: {error}") from error

    problems = _problems(pack, folder)
    if problems:
        raise PackError(f"{folder.name}: " + "; ".join(problems))
    return pack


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


def _normalize(text: str) -> str:
    plain = re.sub(r"['’]s\b", " is", text.lower())
    plain = unicodedata.normalize("NFKD", plain)
    plain = "".join(c for c in plain if not unicodedata.combining(c) and c not in "'’")
    return " ".join(re.findall(r"\w+|\*", plain))


@cache
def _compiled(phrase: str) -> re.Pattern[str]:
    """`huel* gas`: palabras en orden, con pocas en medio.

    `*` acepta cualquier final y `_` pide palabras seguidas: `se_cay* techo`.
    """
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
