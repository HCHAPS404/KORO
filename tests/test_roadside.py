"""Carretera: el mismo motor, con otra identidad y una ubicación que llega por SMS. RF-02, RF-04."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest

from koro.agreement import agreed, changes, corrects
from koro.contracts import CaseFile, ToolOutcome, ToolRequest, ToolResult, TurnInput, Utterance
from koro.contracts import idempotency_key as key
from koro.contracts.case import ActionRecord, Branch, CallerRef, FieldValue, VoiceChoice
from koro.guard.claims import Evidence, forbidden, unproven
from koro.mcp_mocks import Script, World, connect, load_seed
from koro.memory import CallMemory, LocalStore
from koro.packs import PACKS_DIR, load_pack
from koro.specialists.prompt import location_next
from koro.tools import MemoryLedger, ToolGate

pytestmark = pytest.mark.anyio
FOLDER = PACKS_DIR / "roadside"
PACK = load_pack(FOLDER)
PLACE = "I-95 North, shoulder near exit 12"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


class Clock:
    at = datetime(2027, 1, 5, 2, 30, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.at


def new_case(caller: str = "caller_r204", **more: Any) -> CaseFile:
    case = CaseFile(
        case_id=uuid4(),
        pack_id="roadside",
        pack_version="0.1.0",
        caller=CallerRef(caller_id=caller),
        language="es",
        voice=VoiceChoice(voice_id="v", reason="prueba"),
        branch=Branch(category="tire", subtype="flat_tire", confidence=0.9),
    )
    return case.model_copy(update=more)


async def ask(gate: ToolGate, case: CaseFile, role: Any, tool: str, **args: Any) -> ToolResult:
    request = ToolRequest(
        case_id=case.case_id,
        tool=tool,
        args=args,
        idempotency_key=key(case.case_id, "step", tool, ""),
        requested_by=role,
    )
    return await gate.execute(request, case)


@pytest.mark.parametrize("said", ["R204", "r-204", "R 204"])
async def test_an_unknown_phone_uses_the_membership(said: str) -> None:
    number = FieldValue(value=said, source="caller", confirmed=False)
    case = new_case("caller_unknown", fields={"membership": number})
    memory = CallMemory(LocalStore(), PACK)
    await memory.open(case)
    async with connect(World(load_seed(FOLDER), Script(), Clock())) as servers:
        gate = ToolGate(PACK, servers, MemoryLedger(), now=Clock())
        result = await ask(gate, case, "reception", "verificar_pin", pin="2468")
    assert result.status == "ok"
    state = await memory.verified(case.case_id, ToolOutcome(tool="verificar_pin", result=result))
    found = state.case.fields["membership"]
    assert (found.value, found.source, found.confirmed) == ("R204", "tool", True)


async def test_the_link_brings_the_location() -> None:
    clock, case = Clock(), new_case()
    async with connect(World(load_seed(FOLDER), Script(), clock)) as servers:
        gate = ToolGate(PACK, servers, MemoryLedger(), now=clock)
        denied = await ask(gate, case, "dispatch", "pedir_ubicacion")
        assert (denied.status, denied.data["reason"]) == ("denied", "pin_required")
        await ask(gate, case, "reception", "verificar_pin", pin="2468")
        case = case.model_copy(update={"verified": True})
        sent = await gate.execute(
            ToolRequest(
                case_id=case.case_id,
                tool="pedir_ubicacion",
                args={},
                idempotency_key=key(case.case_id, "locate", "pedir_ubicacion", ""),
                requested_by="dispatch",
            ),
            case,
        )
        assert sent.status == "pending" and sent.operation_id
        clock.at += timedelta(seconds=10)
        done = await gate.check(case.case_id, sent.operation_id)
    assert done and done.result.status == "ok" and done.result.verified
    assert done.result.data["location"] == PLACE


async def test_a_link_nobody_opens_ends_in_timeout() -> None:
    clock, case = Clock(), new_case()
    async with connect(World(load_seed(FOLDER), Script(location="ignored"), clock)) as servers:
        gate = ToolGate(PACK, servers, MemoryLedger(), now=clock)
        await ask(gate, case, "reception", "verificar_pin", pin="2468")
        case = case.model_copy(update={"verified": True})
        sent = await ask(gate, case, "dispatch", "pedir_ubicacion")
        assert sent.operation_id
        clock.at += timedelta(minutes=3)
        done = await gate.check(case.case_id, sent.operation_id)
    assert done and done.result.status == "timeout"


async def test_the_location_does_not_change_after_the_order() -> None:
    outcome = ToolOutcome(
        tool="pedir_ubicacion",
        result=ToolResult(status="ok", data={"location": PLACE}, verified=True),
    )
    told = {"location": FieldValue(value="salida 9", source="caller", confirmed=True)}
    memory = CallMemory(LocalStore(), PACK)
    before = new_case(fields=told)
    await memory.open(before)
    assert (await memory.located(before.case_id, outcome)).case.fields["location"].value == PLACE
    order = ActionRecord(
        tool="crear_orden",
        idempotency_key=key(before.case_id, "s", "crear_orden", ""),
        status="ok",
        verified=True,
        requested_by="dispatch",
        updated_at=Clock.at,
    )
    after = new_case(fields=told, actions=[order])
    await memory.open(after)
    kept = await memory.located(after.case_id, outcome)
    assert kept.case.fields["location"].value == "salida 9"
    with pytest.raises(ValueError, match="pedir_ubicacion"):
        await memory.located(
            before.case_id, ToolOutcome(tool="buscar_cliente", result=outcome.result)
        )


def test_first_the_link_and_then_the_words() -> None:
    waiting = {"operation_id": str(uuid4()), "expires_at": Clock.at}

    def turn(*status: str, **fields: Any) -> TurnInput:
        results = [
            {
                "tool": "pedir_ubicacion",
                "result": {"status": s} | (waiting if s == "pending" else {}),
            }
            for s in status
        ]
        return TurnInput.model_validate(
            {
                "specialist": "dispatch",
                "case": new_case(fields=fields),
                "manual_step": "locate",
                "recent_turns": [{"speaker": "caller", "text": "Sí", "language": "es"}],
                "allowed_tools": ["pedir_ubicacion"],
                "tool_results": results,
            }
        )

    assert "`pedir_ubicacion`" in (location_next(PACK, turn()) or "")
    assert "qué vía" in (location_next(PACK, turn("pending")) or "")
    assert "no sirvió" in (location_next(PACK, turn("timeout")) or "")
    known = FieldValue(value=PLACE, source="tool", confirmed=True)
    assert location_next(PACK, turn(location=known)) is None


@pytest.mark.parametrize(
    ("said", "wrong"),
    [
        ("i found the membership, r317.", True),
        ("your pin is confirmed and your membership is active.", True),
        ("ya encontre tu membresia.", True),
        ("ese numero de socio aparece aqui.", True),
        ("what's your membership number?", False),
        ("no puedo decirte si esa membresia esta activa.", False),
        ("marca tu pin en el teclado, por favor.", False),
        ("ya encontre tu orden, la s-2040.", False),
    ],
)
def test_never_says_who_is_a_member(said: str, wrong: bool) -> None:
    assert ("confirms_customer" in forbidden(said)) is wrong


@pytest.mark.parametrize(
    ("answer", "changes"),
    [
        ("Sí, eso es correcto. En realidad, mejor llévenlo al taller Miller's Garage.", True),
        ("No, llévenlo a Miller's Garage.", True),
        ("Yes, that's right. Actually, take it to Miller's Garage.", True),
        ("Sí, está bien.", False),
    ],
)
def test_a_correction_is_not_a_yes(answer: str, changes: bool) -> None:
    fields = {"tow_to": FieldValue(value="casa, Ocaso 45", source="caller", confirmed=False)}
    case = new_case(
        fields=fields, branch=Branch(category="crash", subtype="minor_crash", confidence=0.9)
    )
    recent = [
        Utterance(speaker="koro", role="dispatch", text="¿Lo llevamos a Ocaso 45?", language="es"),
        Utterance(speaker="caller", text=answer, language="es"),
    ]
    assert corrects(case, recent) is changes
    assert agreed(PACK, case, recent) is not changes


def test_repeating_the_noted_place_is_still_a_yes() -> None:
    fields = {"tow_to": FieldValue(value="Miller's Garage", source="caller", confirmed=False)}
    case = new_case(
        fields=fields, branch=Branch(category="crash", subtype="minor_crash", confidence=0.9)
    )
    read = "The tow goes to Miller's Garage. Is that right?"
    answer = "Yes, that's right... actually, take it to Miller's Garage, please."
    recent = [
        Utterance(speaker="koro", role="dispatch", text=read, language="en"),
        Utterance(speaker="caller", text=answer, language="en"),
    ]
    assert agreed(PACK, case, recent) and not corrects(case, recent)


@pytest.mark.parametrize(
    "said",
    [
        "perfecto, miller's garage ya quedo anotado como destino.",
        "si, ya quedo en miller's garage y no en su casa.",
        "entendido, cambio el destino a miller's garage.",
        "i have the tow destination as miller's garage now.",
        "i've updated the order for you.",
    ],
)
def test_an_order_is_not_changed_by_talking(said: str) -> None:
    order = {"tool": "crear_orden", "result": {"status": "ok", "verified": True}}

    def evidence(*results: dict[str, Any]) -> Evidence:
        turn = TurnInput.model_validate(
            {
                "specialist": "dispatch",
                "case": new_case(),
                "manual_step": "close",
                "recent_turns": [{"speaker": "caller", "text": "No", "language": "es"}],
                "allowed_tools": [],
                "tool_results": list(results),
            }
        )
        return Evidence(turn, None, None)

    assert "order_changed" in unproven(said, evidence(order))
    assert "order_changed" not in unproven(said, evidence())


def test_a_plain_no_is_not_a_change() -> None:
    fields = {"tow_to": FieldValue(value="casa, Ocaso 45", source="caller", confirmed=True)}
    case = new_case(fields=fields)

    def said(text: str) -> list[Utterance]:
        return [Utterance(speaker="caller", text=text, language="es")]

    assert not changes(case, said("No, eso es todo, gracias."))
    assert changes(case, said("Espere, en realidad llévelo a Miller's Garage."))
