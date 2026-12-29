"""Segunda lectura: qué se le pregunta al modelo y qué pasa si falla. RF-03, CA-05."""

import asyncio
import json
from types import SimpleNamespace
from typing import Any, cast
from uuid import uuid4

import pytest
from anthropic import AsyncAnthropic
from pydantic import TypeAdapter

from koro.contracts import Branch, CaseFile, TurnInput, Utterance
from koro.contracts.case import ActionRecord, FieldValue
from koro.packs import PACKS_DIR, field_dangers, load_pack
from koro.understanding import Heard, NoteTaker, Reader, next_branch

pytestmark = pytest.mark.anyio
PACK = load_pack(PACKS_DIR / "buildings")
LEAK = Branch(category="water", subtype="pipe_leak", confidence=0.9)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def case(**more: Any) -> CaseFile:
    return CaseFile.model_validate(
        {
            "case_id": uuid4(),
            "pack_id": "buildings",
            "pack_version": "1.0.0",
            "caller": {"caller_id": "caller_4b"},
            "language": "es",
            "voice": {"voice_id": "v", "reason": "prueba"},
        }
        | more
    )


def turn(**more: Any) -> TurnInput:
    return TurnInput.model_validate(
        {
            "specialist": "reception",
            "case": case(**more),
            "manual_step": "understand",
            "recent_turns": [{"speaker": "caller", "text": "Gotea", "language": "es"}],
            "allowed_tools": [],
        }
    )


class FakeClient:
    def __init__(self, answer: Any, delay: float = 0) -> None:
        self.answer, self.delay = answer, delay
        self.sent: dict[str, Any] = {}
        self.messages = self

    async def create(self, **sent: Any) -> Any:
        self.sent = sent
        await asyncio.sleep(self.delay)
        text = self.answer if isinstance(self.answer, str) else json.dumps(self.answer)
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)])


def reader(client: FakeClient, seconds: float = 1) -> Reader:
    return Reader(PACK, cast(AsyncAnthropic, client), "notas del sector", seconds)


async def test_places_the_call() -> None:
    client = FakeClient({"danger": None, "leaf": "pipe_leak", "confidence": 0.9})
    assert await reader(client).read(turn(), ["electric_hazard"]) == Heard(LEAK, "urgent", None)
    assert "electric_hazard" in client.sent["messages"][0]["content"]
    assert "notas del sector" in json.dumps(client.sent["system"], ensure_ascii=False)


async def test_danger_wins_over_the_situation() -> None:
    client = FakeClient({"danger": "gas_smell", "leaf": "repair_visit", "confidence": 0.4})
    heard = await reader(client).read(turn())
    assert heard and heard.danger == "gas_smell"
    assert heard.urgency == "emergency"
    assert heard.branch and heard.branch.subtype == "gas_smell"


async def test_the_model_cannot_place_a_danger_as_a_situation() -> None:
    client = FakeClient({"danger": None, "leaf": None, "confidence": 0})
    assert await reader(client).read(turn()) == Heard(None, None, None)
    leaves = client.sent["output_config"]["format"]["schema"]["properties"]["leaf"]
    assert "gas_smell" not in leaves["anyOf"][0]["enum"]


async def test_a_late_or_broken_answer_is_no_answer() -> None:
    good = {"danger": None, "leaf": None, "confidence": 0}
    assert await reader(FakeClient(good, delay=1), seconds=0.01).read(turn()) is None
    assert await reader(FakeClient("nada")).read(turn()) is None


def test_the_situation_changes_until_there_is_an_order() -> None:
    heard = Heard(LEAK, "urgent", None)
    other = Branch(category="lock", subtype="locked_out", confidence=0.8)
    assert next_branch(case(), heard) == LEAK
    assert next_branch(case(branch=other), heard) == LEAK
    unsure = Heard(LEAK.model_copy(update={"confidence": 0.3}), "urgent", None)
    assert next_branch(case(branch=other), unsure) is None
    assert next_branch(case(branch=other), Heard(None, None, None)) is None
    order = ActionRecord(
        tool="crear_orden",
        idempotency_key="k",
        requested_by="dispatch",
        status="ok",
        updated_at="2027-01-04T21:30:00-05:00",
    )
    assert next_branch(case(branch=other, actions=[order]), heard) is None


def test_a_dangerous_answer_is_an_emergency_whatever_the_model_says() -> None:
    def dangers(near: bool) -> list[str]:
        fields = {"near_electricity": FieldValue(value=near, source="caller")}
        return field_dangers(PACK, case(branch=LEAK, fields=fields))

    assert dangers(True) == ["electric_hazard"]
    assert dangers(False) == []


def leaking(role: str = "dispatch", **more: Any) -> TurnInput:
    said = [
        {"speaker": "koro", "role": "dispatch", "text": "¿Sigue saliendo agua?", "language": "es"},
        {"speaker": "caller", "text": "Sí, y pueden entrar", "language": "es"},
    ]
    return turn(branch=LEAK, **more).model_copy(
        update={
            "specialist": role,
            "recent_turns": TypeAdapter(list[Utterance]).validate_python(said),
        }
    )


def taker(client: FakeClient, seconds: float = 1) -> NoteTaker:
    folder = PACKS_DIR / "buildings"
    return NoteTaker(PACK, cast(AsyncAnthropic, client), folder, seconds)


async def test_notes_only_fill_what_is_blank() -> None:
    found = [{"name": "still_flowing", "value": True}, {"name": "entry_allowed", "value": True}]
    client = FakeClient({"datos": found})
    noted = FieldValue(value=False, source="caller")
    got = await taker(client).take(leaking(fields={"entry_allowed": noted}))
    assert [(item.name, item.value, item.confirmed) for item in got] == [
        ("still_flowing", True, False)
    ]
    assert "entry_allowed" not in client.sent["messages"][0]["content"]


async def test_the_unit_comes_from_the_tool_not_from_the_notes() -> None:
    client = FakeClient({"datos": [{"name": "unit", "value": "5B"}]})
    assert await taker(client).take(leaking()) == []


async def test_a_call_without_notes_goes_on() -> None:
    assert await taker(FakeClient("no es JSON")).take(leaking()) == []
    assert await taker(FakeClient({"datos": []}, delay=1), 0.01).take(leaking()) == []
    assert await taker(FakeClient({"datos": []})).take(leaking(role="technician_outbound")) == []
