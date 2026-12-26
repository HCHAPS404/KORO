"""Memoria de la llamada: nadie repite un dato y nada se confirma solo. RF-09, RF-11, RNF-07."""

import asyncio
from typing import Any
from uuid import uuid4

import pytest
from fakeredis import FakeAsyncRedis

from koro.contracts import (
    ActionProposal,
    CaseFile,
    FieldUpdate,
    ToolOutcome,
    ToolResult,
    TurnOutput,
)
from koro.contracts.case import Branch, CallerRef, FieldValue, VoiceChoice, WriteDenied
from koro.contracts.common import Scalar
from koro.memory import (
    CallMemory,
    CallState,
    CallStore,
    LocalStore,
    RedisStore,
    turn_input,
)
from koro.packs import PACKS_DIR, load_pack, missing_fields

pytestmark = pytest.mark.anyio
PACK = load_pack(PACKS_DIR / "buildings")


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(params=["local", "redis"])
def store(request: pytest.FixtureRequest) -> CallStore:
    return LocalStore() if request.param == "local" else RedisStore(FakeAsyncRedis())


def case(leaf: str | None = "ceiling_leak", **changes: Any) -> CaseFile:
    data: dict[str, Any] = {
        "case_id": uuid4(),
        "pack_id": "buildings",
        "pack_version": "1.0.0",
        "caller": CallerRef(caller_id="caller_4b"),
        "language": "es",
        "branch": Branch(category="water", subtype=leaf, confidence=0.9) if leaf else None,
        "active_specialist": "dispatch",
        "voice": VoiceChoice(voice_id="v", reason="prueba"),
    }
    return CaseFile.model_validate(data | changes)


def output(step: str = "complete_fields", **fields: tuple[Scalar, bool]) -> TurnOutput:
    return TurnOutput(
        confidence=0.9,
        handoff_request=None,
        action=None,
        say="x",
        fields_filled=[
            FieldUpdate(name=name, value=value, confirmed=confirmed)
            for name, (value, confirmed) in fields.items()
        ],
        next_step=step,
    )


async def talk(
    store: CallStore, *lines: str, leaf: str | None = "ceiling_leak"
) -> tuple[CallMemory, CaseFile]:
    """Líneas alternas: quien llama, KORO, quien llama…"""
    memory, file = CallMemory(store, PACK), case(leaf)
    await memory.open(file, "complete_fields")
    for i, line in enumerate(lines):
        if i % 2:
            await memory.spoke(file.case_id, "dispatch", line)
        else:
            await memory.heard(file.case_id, line, "es")
    return memory, file


async def test_a_new_value_is_not_confirmed_even_if_the_model_says_so(store: CallStore) -> None:
    memory, file = await talk(store, "Es el techo del baño y pueden entrar")
    state = await memory.learned(
        file.case_id, output(leak_source=("techo del baño", True), entry_allowed=(True, True))
    )
    assert state.case.fields["leak_source"] == FieldValue(value="techo del baño", source="caller")
    assert not state.case.fields["entry_allowed"].confirmed


async def test_reading_it_back_and_a_yes_confirm_it(store: CallStore) -> None:
    memory, file = await talk(store, "Es el techo del baño")
    await memory.learned(file.case_id, output(leak_source=("techo del baño", False)))
    await memory.spoke(file.case_id, "dispatch", "¿Creo la orden por el techo del baño?")
    await memory.heard(file.case_id, "Sí, dale", "es")
    # Haiku a veces lo repite con otras palabras.
    said = output(leak_source=("el techo del baño", True))
    state = await memory.learned(file.case_id, said)
    assert state.case.fields["leak_source"] == FieldValue(
        value="techo del baño", source="caller", confirmed=True
    )


@pytest.mark.parametrize("answer", ["No, espera", "Espera, es la cocina", "Mejor no"])
async def test_a_no_confirms_nothing(answer: str) -> None:
    memory, file = await talk(LocalStore(), "Es el techo del baño")
    await memory.learned(file.case_id, output(leak_source=("techo del baño", False)))
    await memory.spoke(file.case_id, "dispatch", "¿Creo la orden por el techo del baño?")
    await memory.heard(file.case_id, answer, "es")
    state = await memory.learned(file.case_id, output(leak_source=("techo del baño", True)))
    assert not state.case.fields["leak_source"].confirmed


async def test_changing_your_mind_undoes_the_confirmation(store: CallStore) -> None:
    memory, file = await talk(store, "El techo del baño")
    fields = {"leak_source": FieldValue(value="techo del baño", source="caller", confirmed=True)}
    await memory.write(file.case_id, "specialist", fields=fields)
    state = await memory.learned(file.case_id, output(leak_source=("tubo de la cocina", False)))
    assert state.case.fields["leak_source"] == FieldValue(
        value="tubo de la cocina", source="caller"
    )


async def test_the_caller_cannot_change_what_a_tool_said(store: CallStore) -> None:
    memory, file = await talk(store, "Vivo en el 5B")
    result = ToolResult(status="ok", verified=True, data={"customer_id": "c", "unit": "4B"})
    await memory.verified(file.case_id, ToolOutcome(tool="verificar_pin", result=result))
    state = await memory.learned(file.case_id, output(unit=("5B", True)))
    assert state.case.fields["unit"] == FieldValue(value="4B", source="tool", confirmed=True)


async def test_only_fields_of_this_case_and_of_the_right_type(store: CallStore) -> None:
    memory, file = await talk(store, "Sigue cayendo")
    state = await memory.learned(
        file.case_id,
        output(
            visit_slot=("s_1", False),
            still_flowing=("sí", False),
            entry_allowed=("quizás", False),
            started_at=("sin_dato", False),
        ),
    )
    assert {k: v.value for k, v in state.case.fields.items()} == {"still_flowing": True}


async def test_missing_shrinks_as_the_caller_talks(store: CallStore) -> None:
    memory, file = await talk(store, "Sigue cayendo", leaf="ceiling_leak")
    before = missing_fields(PACK, file)
    state = await memory.learned(file.case_id, output(still_flowing=(True, False)))
    assert set(before) - set(missing_fields(PACK, state.case)) == {"still_flowing"}


async def test_old_turns_become_a_short_summary(store: CallStore) -> None:
    lines = [f"frase número {i} " + "larga " * 30 for i in range(40)]
    memory, file = await talk(store, "Se me inunda el baño", *lines)
    state = await memory.get(file.case_id)
    assert len(state.turns) == 6
    assert state.summary.startswith("Persona: Se me inunda el baño")
    assert "\n…\n" in state.summary
    assert state.summary.count("…\n") >= 1
    assert "número 33" in state.summary
    assert len(state.summary) < 1000


async def test_an_interruption_keeps_only_what_sounded(store: CallStore) -> None:
    memory, file = await talk(store, "Hola", "Voy a crear una orden por la fuga.", "Espera")
    state = await memory.interrupted(file.case_id, "Voy a crear")
    assert (state.turns[1].text, state.turns[1].interrupted) == ("Voy a crear", True)
    assert state.turns[2].text == "Espera"


async def test_the_pin_is_never_stored(store: CallStore) -> None:
    memory, file = await talk(store)
    await memory.goto(file.case_id, "verify")
    state = await memory.heard(file.case_id, "dos cuatro seis ocho", "es")
    assert state.turns[-1].text == "[número oculto]"


async def test_layers_write_at_once_without_losing_anything(store: CallStore) -> None:
    memory, file = await talk(store)
    await asyncio.gather(
        memory.write(file.case_id, "telephony", verified=True),
        memory.write(file.case_id, "perception", language="en"),
        memory.write(file.case_id, "understanding", urgency="urgent"),
        memory.heard(file.case_id, "Hola", "es"),
        memory.learned(file.case_id, output(still_flowing=(True, False))),
    )
    state = await memory.get(file.case_id)
    assert (state.case.verified, state.case.language, state.case.urgency) == (True, "en", "urgent")
    assert len(state.turns) == 1
    assert "still_flowing" in state.case.fields


async def test_a_layer_cannot_write_what_is_not_its_own(store: CallStore) -> None:
    memory, file = await talk(store)
    with pytest.raises(WriteDenied):
        await memory.write(file.case_id, "specialist", verified=True)
    assert not (await memory.get(file.case_id)).case.verified


async def test_a_redeploy_continues_the_same_call() -> None:
    redis = FakeAsyncRedis()
    memory, file = await talk(RedisStore(redis), "Se me inunda el baño")
    again = await CallMemory(RedisStore(redis), PACK).open(file)
    assert again == await memory.get(file.case_id)
    assert again.turns[0].text == "Se me inunda el baño"


async def test_history_waits_for_the_pin(store: CallStore) -> None:
    memory, file = CallMemory(store, PACK), case()
    state = await memory.open(file, history="Llamadas anteriores: orden E-1040")
    assert turn_input(state, allowed_tools=[]).summary == ""
    await memory.write(file.case_id, "telephony", verified=True)
    state = await memory.get(file.case_id)
    assert "E-1040" in turn_input(state, allowed_tools=[]).summary


async def test_unknown_call(store: CallStore) -> None:
    with pytest.raises(LookupError):
        await CallMemory(store, PACK).heard(uuid4(), "Hola", "es")


def test_state_survives_json() -> None:
    state = CallState(case=case(), step="greet")
    assert CallState.model_validate_json(state.model_dump_json()) == state


async def test_a_yes_confirms_all_when_the_action_is_asked_for(store: CallStore) -> None:
    """Haiku pide la orden, pero a veces no marca los datos como confirmados."""
    memory, file = await talk(store, "Es el techo del baño y pueden entrar")
    first = output(leak_source=("techo del baño", False), entry_allowed=(True, False))
    await memory.learned(file.case_id, first)
    await memory.spoke(file.case_id, "dispatch", "Es el techo del baño y entramos, ¿está bien?")
    await memory.heard(file.case_id, "Sí, y sigue goteando, pero nada eléctrico cerca", "es")

    quiet = await memory.learned(file.case_id, output(still_flowing=(True, False)))
    assert not quiet.case.fields["leak_source"].confirmed

    asks = ActionProposal(tool="crear_orden", args=[])
    said = output(near_electricity=(False, False)).model_copy(update={"action": asks})
    fields = (await memory.learned(file.case_id, said)).case.fields
    assert fields["leak_source"].confirmed
    assert fields["entry_allowed"].confirmed
    # Lo que se acaba de oír nadie lo ha leído todavía.
    assert not fields["near_electricity"].confirmed
