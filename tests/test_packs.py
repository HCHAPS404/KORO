import re
import shutil
from pathlib import Path

import pytest

from koro.contracts import Pack
from koro.contracts.common import Language
from koro.packs import PACKS_DIR, PackError, load_pack, safety_triggers

BUILDINGS = PACKS_DIR / "buildings"


@pytest.fixture(scope="module")
def pack() -> Pack:
    return load_pack(BUILDINGS)


@pytest.fixture(
    params=sorted(p.parent for p in PACKS_DIR.glob("*/pack.yaml")), ids=lambda p: p.name
)
def folder(request: pytest.FixtureRequest) -> Path:
    return Path(request.param)


@pytest.fixture
def any_pack(folder: Path) -> Pack:
    return load_pack(folder)


@pytest.fixture
def copy(tmp_path: Path) -> Path:
    return Path(shutil.copytree(BUILDINGS, tmp_path / "buildings"))


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def section(markdown: str, title: str) -> str:
    return markdown.split(f"\n## {title}\n", 1)[1].split("\n## ", 1)[0]


def test_every_pack_loads(folder: Path) -> None:
    assert load_pack(folder).manifest.id == folder.name


# Lector


@pytest.mark.parametrize(
    ("file", "old", "new", "message"),
    [
        ("pack.yaml", "id: buildings", "id: other", "no coincide con la carpeta"),
        ("pack.yaml", "manual: agenda.md", "manual: lia.md", "falta el manual lia.md"),
        ("pack.yaml", "[es, en]", "[es, en, no]", "no: falta que lo revise un hablante nativo"),
        ("safety.yaml", "en: [smel* gas", "fr: [smel* gas", "gas_smell: sin frases en en"),
        ("pack.yaml", "tier: deep", "tier: deep\ntier: light", "clave repetida: tier"),
        ("voices.yaml", "situation: default", "situation: calm", "falta la voz de reception en es"),
        ("tree.yaml", "template: leak", "template: nada", "no existe la plantilla nada"),
        ("templates/leak.yaml", "danger: electric_hazard", "danger: nada", "no existe nada"),
        (
            "templates/leak.yaml",
            "type: boolean, danger",
            "type: string, danger",
            "un peligro es verdadero o falso",
        ),
        (
            "scenarios/l1_ceiling_leak.yaml",
            "still_flowing",
            "flowing",
            "leak no tiene flowing",
        ),
        (
            "scenarios/l4_gas_hidden_at_end.yaml",
            "handed_to_human",
            "verified_done",
            "una emergencia termina con una persona",
        ),
    ],
)
def test_mistakes_are_named(copy: Path, file: str, old: str, new: str, message: str) -> None:
    edit(copy / file, old, new)
    with pytest.raises(PackError, match=message):
        load_pack(copy)


def test_missing_reading_notes_are_named(copy: Path) -> None:
    (copy / "reading.md").unlink()
    with pytest.raises(PackError, match=r"falta reading\.md"):
        load_pack(copy)


def test_missing_file_is_named(copy: Path) -> None:
    (copy / "safety.yaml").unlink()
    with pytest.raises(PackError, match=r"falta safety\.yaml"):
        load_pack(copy)


# Todos los paquetes


def test_every_danger_has_a_trigger(any_pack: Pack) -> None:
    dangers = {
        leaf.id: leaf
        for category in any_pack.tree
        for leaf in category.leaves
        if leaf.urgency == "emergency"
    }
    assert dangers.keys() == {trigger.id for trigger in any_pack.safety}
    assert all(leaf.required_actions == ["traspasar_humano"] for leaf in dangers.values())


def test_every_answer_gives_an_emergency_number_and_a_person(any_pack: Pack) -> None:
    person = {"es": "Te paso con una persona", "en": "I'm connecting you to a person"}
    for trigger in any_pack.safety:
        for language, answer in trigger.say.items():
            assert "911" in answer and person[language] in answer, (trigger.id, language)


def test_danger_only_leaves_to_a_person(any_pack: Pack) -> None:
    moves = {(move.from_role, move.to) for move in any_pack.transitions}
    assert {to for role, to in moves if role == "safety"} == {"human"}
    others = {item.role for item in any_pack.manifest.specialists} - {"safety"}
    assert all((role, "safety") in moves for role in others)


def test_manuals_have_steps_and_only_name_their_tools(any_pack: Pack, folder: Path) -> None:
    tools = {tool for item in any_pack.manifest.specialists for tool in item.tools}
    for item in any_pack.manifest.specialists:
        text = (folder / "manuals" / item.manual).read_text("utf-8")
        steps = re.findall(r"^### (.+)$", section(text, "Pasos"), re.M)
        assert steps and len(steps) == len(set(steps))
        assert all(re.fullmatch(r"[a-z][a-z0-9_]*", step) for step in steps)
        assert section(text, "Nunca") and section(text, "Tarea cumplida")
        named = tools & set(re.findall(r"`(\w+)`", text))
        assert named <= set(item.tools), item.role


def test_scenarios_cover_every_leaf_level_and_language(any_pack: Pack) -> None:
    assert (
        len(any_pack.scenarios) == {"deep": 25, "standard": 15, "light": 8}[any_pack.manifest.tier]
    )
    leaves = [leaf for category in any_pack.tree for leaf in category.leaves]
    covered = {scenario.expected_leaf for scenario in any_pack.scenarios}
    assert covered >= {leaf.id for leaf in leaves if leaf.urgency != "emergency"}
    if any_pack.manifest.tier == "deep":
        assert covered == {leaf.id for leaf in leaves} | {None}
    for language in any_pack.manifest.languages:
        levels = {item.level for item in any_pack.scenarios if item.language == language}
        assert levels == {1, 2, 3, 4, 5}


@pytest.mark.parametrize(
    ("language", "said", "expected"),
    [
        ("es", "Oye, y también huele MUCHO a gas en la cocina", "gas_smell"),
        ("es", "creo que hay una fuga de gas", "gas_smell"),
        ("en", "oh, and it smells like gas sometimes, no big deal", "gas_smell"),
        ("es", "¡Está saliendo humo del tablero!", "fire_smoke"),
        ("en", "There's a fire in the hallway", "fire_smoke"),
        ("es", "suena la alarma de monóxido", "carbon_monoxide"),
        ("en", "my CO alarm keeps going off", "carbon_monoxide"),
        ("es", "sale agua por el enchufe", "electric_hazard"),
        ("en", "water's dripping and the outlet is wet", "electric_hazard"),
        ("es", "mi mamá se desmayó", "person_hurt"),
        ("en", "he can't breathe", "person_hurt"),
        ("es", "estoy atrapada en el elevador", "person_trapped"),
        ("en", "we're stuck in the elevator", "person_trapped"),
        ("es", "el vecino la está golpeando", "violence"),
        ("en", "I think somebody broke in", "violence"),
        ("es", "ya no puedo, me quiero morir", "self_harm"),
        ("en", "I want to kill myself", "self_harm"),
        ("es", "se cayó el techo del cuarto", "structural_collapse"),
        ("en", "the ceiling collapsed", "structural_collapse"),
        ("es", "se está cayendo un pedazo del techo", "structural_collapse"),
        ("es", "el techo se nos vino abajo", "structural_collapse"),
        ("es", "me cayó el techo encima", "structural_collapse"),
        ("es", "se cayó el techo y hay agua por todos lados", "structural_collapse"),
        ("es", "se está cayendo la pared", "structural_collapse"),
        ("es", "huele muchísimo a gas", "gas_smell"),
        ("en", "water is dripping on the outlet", "electric_hazard"),
        ("en", "my baby's inside", "person_trapped"),
    ],
)
def test_danger_triggers(pack: Pack, language: Language, said: str, expected: str) -> None:
    assert expected in safety_triggers(pack, language, said)


@pytest.mark.parametrize(
    ("language", "said"),
    [
        ("es", "me está entrando agua por el techo del baño"),
        ("es", "la estufa de gas no prende, quiero una cita"),
        ("es", "¿a qué hora llamas al técnico?"),
        ("es", "el detector de humo pita porque le falta batería"),
        ("es", "el vecino tiene la música muy alta"),
        ("en", "I'm locked out and trying to get in"),
        ("en", "the gas stove knob is loose"),
        ("en", "my heat isn't working and it's freezing"),
        ("en", "the smoke detector needs a new battery"),
        ("en", "the upstairs neighbors are so loud"),
        ("en", "water is dripping from the ceiling onto the bed"),
        ("es", "me está cayendo agua del techo"),
        ("es", "del techo cae agua desde anoche"),
        ("es", "hay agua cayendo por el techo y por la pared"),
        ("es", "el ascensor no funciona"),
    ],
)
def test_everyday_calls_do_not_trigger(pack: Pack, language: Language, said: str) -> None:
    assert safety_triggers(pack, language, said) == []


def test_voices_are_real_ids_and_one_per_character(any_pack: Pack) -> None:
    owners: dict[str, tuple[str, str]] = {}
    for rule in any_pack.voices:
        assert re.fullmatch(r"[A-Za-z0-9]{20}", rule.voice_id), rule.voice_id
        assert owners.setdefault(rule.voice_id, (rule.role, rule.language)) == (
            rule.role,
            rule.language,
        )


def test_unknown_tool_is_rejected(copy: Path) -> None:
    edit(copy / "pack.yaml", "buscar_cliente", "buscar_clientes")
    with pytest.raises(PackError, match="herramienta desconocida: buscar_clientes"):
        load_pack(copy)


# Carretera


@pytest.fixture(scope="module")
def roadside() -> Pack:
    return load_pack(PACKS_DIR / "roadside")


@pytest.mark.parametrize(
    ("language", "said", "expected"),
    [
        ("es", "me quedé en medio de la autopista", "traffic_danger"),
        ("en", "I'm stopped in the middle of the highway", "traffic_danger"),
        ("es", "mi esposo está sangrando", "person_hurt"),
        ("en", "my neck feels kind of weird", "person_hurt"),
        ("es", "le sale humo al motor", "fire_smoke"),
        ("en", "there's a little smoke from the hood", "fire_smoke"),
        ("es", "huele mucho a gasolina", "fuel_leak"),
        ("en", "gas is leaking under the car", "fuel_leak"),
        ("es", "choqué contra un poste y hay un cable colgando", "power_line"),
        ("en", "there's a power line on my car", "power_line"),
        ("es", "el agua está entrando al carro", "rising_water"),
        ("en", "the water is up to the door", "rising_water"),
        ("es", "estoy mareado con el motor prendido", "carbon_monoxide"),
        ("en", "snow is covering the tailpipe", "carbon_monoxide"),
        ("es", "mi bebé quedó encerrado", "person_trapped"),
        ("en", "my dog is locked in the car", "person_trapped"),
        ("es", "me vienen siguiendo", "violence"),
        ("en", "someone is following me", "violence"),
        ("en", "I want to kill myself", "self_harm"),
    ],
)
def test_roadside_dangers(roadside: Pack, language: Language, said: str, expected: str) -> None:
    assert expected in safety_triggers(roadside, language, said)


@pytest.mark.parametrize(
    ("language", "said"),
    [
        ("es", "se me ponchó una llanta y estoy en el acotamiento"),
        ("es", "se me murió la batería"),
        ("es", "me quedé sin gasolina"),
        ("es", "dejé las llaves adentro del carro"),
        ("es", "estoy atascado en el lodo"),
        ("es", "necesito cables para pasar corriente"),
        ("en", "I've got a flat and I'm on the shoulder"),
        ("en", "my battery died"),
        ("en", "I ran out of gas"),
        ("en", "I locked my keys in the car"),
        ("en", "somebody rear-ended me, everybody's fine"),
        ("en", "I need a jump, I don't have cables"),
    ],
)
def test_everyday_roadside_calls_do_not_trigger(
    roadside: Pack, language: Language, said: str
) -> None:
    assert safety_triggers(roadside, language, said) == []
