"""El sí que confirma los datos lo decide el servidor. RF-11."""

from uuid import uuid4

import pytest

from koro.agreement import agreed, ready
from koro.contracts import CaseFile, Utterance
from koro.contracts.case import Branch, CallerRef, FieldValue, VoiceChoice
from koro.packs import PACKS_DIR, load_pack

PACK = load_pack(PACKS_DIR / "buildings")
READ = "Es una fuga en el techo del baño y podemos entrar. ¿Está bien?"


def case(*without: str) -> CaseFile:
    values = {
        "leak_source": "techo del baño",
        "near_electricity": False,
        "still_flowing": True,
        "entry_allowed": True,
    }
    return CaseFile(
        case_id=uuid4(),
        pack_id="buildings",
        pack_version="1.0.0",
        caller=CallerRef(caller_id="caller_4b"),
        language="es",
        branch=Branch(category="water", subtype="ceiling_leak", confidence=0.9),
        fields={
            name: FieldValue(value=value, source="caller")
            for name, value in values.items()
            if name not in without
        },
        voice=VoiceChoice(voice_id="v", reason="prueba"),
    )


def talk(*lines: str) -> list[Utterance]:
    """La última la dice quien llama; las demás, KORO."""
    return [
        Utterance(speaker="caller", text="Hola", language="es"),
        *(Utterance(speaker="koro", role="dispatch", text=t, language="es") for t in lines[:-1]),
        Utterance(speaker="caller", text=lines[-1], language="es"),
    ]


@pytest.mark.parametrize(
    "answer",
    [
        "Sí",
        "Sí, pueden entrar. ¿A qué hora llegan?",
        "Bueno, sí, está bien",
        "Ya lo confirmé: pueden entrar",
        "Um... yeah. Okay.",
        "That’s right",
        "Correcto",
        "Sí, no hay problema",
        "Oui, c'est ça",
        "Ja, genau",
        "Да, верно",
        "Tak, zgadza się",
        "はい、お願いします",
        "네, 맞아요",
        "是的，可以",
    ],
)
def test_a_clear_yes(answer: str) -> None:
    assert agreed(PACK, case(), talk(READ, answer))


@pytest.mark.parametrize(
    "answer",
    [
        "No",
        "No, es la cocina",
        "Sí, pero no es el techo",
        "Espera, sí, déjame ver",
        "Si quieren entrar, que avisen",
        "¿A qué hora llegan?",
        "Да, но не из потолка",
        "是的，但不是天花板",
        "Yes, wait, it's the kitchen",
    ],
)
def test_not_a_yes(answer: str) -> None:
    assert not agreed(PACK, case(), talk(READ, answer))


def test_the_yes_must_answer_the_data() -> None:
    assert not agreed(PACK, case(), talk("¿Me oyes bien?", "Sí"))
    assert not agreed(PACK, case(), talk("Voy a crear la orden por el techo del baño.", "Sí"))
    # Lo leyó antes de una herramienta y preguntó después: es el mismo turno.
    assert agreed(PACK, case(), talk("Es el techo del baño.", "¿Está bien?", "Sí"))


def test_an_interrupted_question_still_counts() -> None:
    """La persona contesta antes de oír el final: lo que sonó ya no trae la pregunta."""
    said = talk("Es el techo del baño y podemos entrar.", "¡Sí, pasen ya!")
    said[1] = said[1].model_copy(update={"interrupted": True})
    assert agreed(PACK, case(), said)


def test_nothing_is_ready_with_a_missing_field() -> None:
    assert ready(PACK, case(), talk(READ, "Sí"))
    assert not ready(PACK, case("entry_allowed"), talk(READ, "Sí"))
    assert not ready(PACK, case(), talk(READ, "No sé"))
