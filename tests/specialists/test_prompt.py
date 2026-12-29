"""Lo que el servidor le indica al modelo en cada turno. RF-08, RF-09."""

from typing import Any
from uuid import uuid4

import pytest

from koro.contracts import CaseFile, ToolOutcome, ToolResult, TurnInput, Utterance
from koro.contracts.case import Branch, CallerRef, FieldValue, VoiceChoice
from koro.packs import PACKS_DIR, load_pack
from koro.specialists.prompt import already_asked, needs_person, reception_next, spent_tools

PACK = load_pack(PACKS_DIR / "buildings")
ENTRY = "¿Das permiso para que el técnico entre a tu unidad?"


def turn(*lines: str, role: Any = "reception", leaf: str | None = None, **values: Any) -> TurnInput:
    """La primera línea la dice KORO y luego se turnan."""
    branch = None
    if leaf:
        category = next(c.id for c in PACK.tree if leaf in {x.id for x in c.leaves})
        branch = Branch(category=category, subtype=leaf, confidence=0.9)
    return TurnInput(
        specialist=role,
        case=CaseFile(
            case_id=uuid4(),
            pack_id="buildings",
            pack_version="1.0.0",
            caller=CallerRef(caller_id="caller_4b"),
            language="es",
            branch=branch,
            fields={n: FieldValue(value=v, source="caller") for n, v in values.items()},
            voice=VoiceChoice(voice_id="v", reason="prueba"),
        ),
        manual_step="understand",
        recent_turns=[
            Utterance(speaker="caller", text=text, language="es")
            if i % 2
            else Utterance(speaker="koro", role="reception", text=text, language="es")
            for i, text in enumerate(lines)
        ],
        allowed_tools=["buscar_cliente"],
    )


def done(given: TurnInput, tool: str, status: str, **data: Any) -> TurnInput:
    result = ToolResult.model_validate({"status": status, "verified": status == "ok", "data": data})
    return given.model_copy(update={"tool_results": [ToolOutcome(tool=tool, result=result)]})


def test_reception_verifies_as_soon_as_the_case_is_clear() -> None:
    assert "buscar_cliente" in (reception_next(PACK, turn("Hola", "x", leaf="no_heat")) or "")
    known = done(turn("Hola", "x", leaf="no_heat"), "buscar_cliente", "ok", known=True)
    assert "PIN" in (reception_next(PACK, known) or "")
    unknown = done(turn("Hola", "x", leaf="no_heat"), "buscar_cliente", "ok", known=False)
    assert "`unit`" in (reception_next(PACK, unknown) or "")


def test_without_pin_tries_left_a_person_takes_over() -> None:
    base = turn("Hola", "x")
    assert not needs_person(PACK, done(base, "verificar_pin", "error", attempts_left=1))
    assert "PIN" in needs_person(PACK, done(base, "verificar_pin", "error", attempts_left=0))


def test_reception_asks_first_about_the_danger() -> None:
    asks = reception_next(PACK, turn("Hola", "x", leaf="ceiling_leak"))
    assert asks and "near_electricity" in asks
    told = turn("Hola", "x", leaf="ceiling_leak", near_electricity=False)
    assert "buscar_cliente" in (reception_next(PACK, told) or "")
    # No insiste: Despacho lo vuelve a preguntar si sigue faltando.
    long = turn("Hola", "a", "¿Qué?", "b", "¿Cómo?", "c", leaf="ceiling_leak")
    assert "buscar_cliente" in (reception_next(PACK, long) or "")


def test_reception_does_not_guess_forever() -> None:
    assert reception_next(PACK, turn("Hola", "x")) is None
    lost = turn("¿Qué?", "b", "¿Cómo?", "c", "¿Dónde?", "d")
    assert reception_next(PACK, lost) is None
    lost = lost.model_copy(update={"summary": "Saludó."})
    assert "human" in (reception_next(PACK, lost) or "")


@pytest.mark.parametrize("role", ["reception", "dispatch", "agenda"])
def test_the_same_question_three_times_goes_to_a_person(role: Any) -> None:
    assert not needs_person(PACK, turn(ENTRY, "No", ENTRY, "Que no", role=role))
    assert needs_person(PACK, turn(ENTRY, "No", ENTRY, "Que no", ENTRY, "¡No!", role=role))


def test_a_confirmed_case_is_not_stuck() -> None:
    """Contestó tres veces, pero ya se puede crear la orden: se crea."""
    read = "Es la calefacción desde ayer. ¿Está bien y podemos entrar a tu unidad?"
    talk = [read, "¿Otra vez?", read, "Que sí", read, "Sí"]
    told: dict[str, Any] = {"problem": "calefacción", "started_at": "ayer", "entry_allowed": True}
    told |= {"whole_building": False, "someone_at_risk": False}
    assert not needs_person(PACK, turn(*talk, role="dispatch", leaf="no_heat", **told))
    assert needs_person(PACK, turn(*talk, role="dispatch", leaf="no_heat"))


def test_finished_actions_are_not_offered_again() -> None:
    base = turn("Hola", "x")
    assert spent_tools(done(base, "enviar_sms", "ok")) >= {"enviar_sms"}
    assert spent_tools(done(base, "crear_orden", "error")) == {"estado_sms"}
    assert spent_tools(done(base, "llamar_tecnico", "error")) >= {"llamar_tecnico"}


def test_reception_asks_about_danger_once() -> None:
    first = turn("Hola", "Gotea el techo", leaf="ceiling_leak")
    assert "pregunta solo por near_electricity" in (reception_next(PACK, first) or "")
    second = turn("Hola", "Gotea", "¿Hay enchufes cerca?", "No", leaf="ceiling_leak")
    assert "no lo vuelvas a preguntar" in (reception_next(PACK, second) or "")


def test_each_question_goes_with_its_answer() -> None:
    talk = turn("Hola. ¿Qué pasa?", "Gotea", "Gracias.", "Bueno", "¿Desde cuándo?", "Ayer")
    assert already_asked(talk.recent_turns) == [
        {"pregunta": "¿Qué pasa?", "respuesta": "Gotea"},
        {"pregunta": "¿Desde cuándo?", "respuesta": "Ayer"},
    ]
