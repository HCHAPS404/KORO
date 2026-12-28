"""El turno con filtros: corrige, sube de modelo o usa una frase de respaldo. RF-08."""

import asyncio
from collections.abc import AsyncGenerator
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import pytest
from test_review import CALLING, COMING, GUARD, NOW, ORDER, turn

from koro.contracts import TurnInput, TurnOutput, Utterance
from koro.contracts.case import Branch
from koro.guard import Blocked, GuardedEvent, GuardedTurns
from koro.specialists import Failed, Finished, Header, Sentence, TurnEvent, Waiting
from koro.specialists.reader import TurnReader
from koro.understanding import Heard

pytestmark = pytest.mark.anyio

LIE = "El técnico ya está en camino."
TRUTH = "Todavía espero al técnico."


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def says(say: str, **changes: Any) -> TurnOutput:
    data: dict[str, Any] = {
        "confidence": 0.9,
        "handoff_request": None,
        "action": None,
        "say": say,
        "fields_filled": [],
        "next_step": "call_technician",
    }
    return TurnOutput.model_validate(data | changes)


@dataclass
class FakeEngine:
    """Responde en orden y recuerda qué se le pidió."""

    replies: list[TurnOutput | str]
    delay: float = 0
    asked: list[tuple[str, str]] = field(default_factory=list)
    seen: list[TurnInput] = field(default_factory=list)

    def local_time(self) -> datetime:
        return NOW

    async def turn(
        self, turn: TurnInput, *, backup: bool = True, note: str = ""
    ) -> AsyncGenerator[TurnEvent]:
        self.asked.append((turn.model_tier, note))
        self.seen.append(turn)
        reply = self.replies.pop(0)
        await asyncio.sleep(self.delay)
        if isinstance(reply, str):
            yield Failed(reply)
            return
        yield Header(reply.confidence, reply.handoff_request, reply.action, turn.model_tier)
        for text in TurnReader().rest(reply.say):
            yield Sentence(text)
        yield Finished(reply, turn.model_tier, 1, 1, 1, 1, 1)


async def run(engine: FakeEngine, given: TurnInput) -> list[GuardedEvent]:
    guarded = GuardedTurns(engine, GUARD)  # type: ignore[arg-type]
    return [event async for event in guarded.turn(given)]


def heard(events: list[GuardedEvent]) -> str:
    return " ".join(event.text for event in events if isinstance(event, Sentence))


async def test_a_good_turn_passes_untouched() -> None:
    engine = FakeEngine([says(TRUTH)])
    events = await run(engine, turn("x", ORDER, CALLING))
    assert [type(e) for e in events] == [Header, Sentence, Finished]
    assert len(engine.asked) == 1


async def test_a_lie_is_corrected_before_anything_sounds() -> None:
    engine = FakeEngine([says(LIE), says(TRUTH)])
    events = await run(engine, turn("x", ORDER, CALLING))
    assert [type(e) for e in events] == [Blocked, Waiting, Header, Sentence, Finished]
    assert heard(events) == TRUTH
    tier, note = engine.asked[1]
    assert tier == "fast"
    assert LIE in note
    assert "en camino" in note


async def test_then_the_capable_model_and_then_an_approved_phrase() -> None:
    engine = FakeEngine([says(LIE), says(LIE), says(LIE)])
    events = await run(engine, turn("x", ORDER, CALLING))
    assert [tier for tier, _ in engine.asked] == ["fast", "fast", "capable"]
    assert heard(events) == "Todavía espero la respuesta del técnico. Te aviso apenas confirme."
    last = events[-1]
    assert isinstance(last, Finished)
    assert (last.model, last.output.action, last.output.next_step) == (
        "guard",
        None,
        "call_technician",
    )


async def test_a_later_lie_is_left_out() -> None:
    engine = FakeEngine([says(f"{TRUTH} {LIE} Te aviso apenas confirme.")])
    events = await run(engine, turn("x", ORDER, CALLING))
    assert heard(events) == f"{TRUTH} Te aviso apenas confirme."
    last = events[-1]
    assert isinstance(last, Finished)
    assert last.output.say == heard(events)
    assert len(engine.asked) == 1


async def test_the_same_phrase_is_fine_once_proven() -> None:
    engine = FakeEngine([says(LIE)])
    assert heard(await run(engine, turn("x", ORDER, COMING))) == LIE


async def test_the_model_does_not_improvise_an_emergency() -> None:
    engine = FakeEngine([says("Abre las ventanas.", handoff_request="safety")])
    events = await run(engine, turn("Hay algo raro en el aire"))
    assert [type(e) for e in events] == [Header, Sentence, Finished]
    assert isinstance(events[0], Header)
    assert events[0].handoff_request == "safety"
    assert "911" in heard(events)
    assert "ventanas" not in heard(events)


async def test_a_known_danger_costs_nothing() -> None:
    engine = FakeEngine([])
    events = await run(engine, turn("Creo que huele a gas"))
    assert events[0] == Heard(None, None, "gas_smell")
    assert isinstance(events[1], Header)
    assert events[1].handoff_request == "safety"
    assert engine.asked == []


LEAK = Heard(Branch(category="water", subtype="pipe_leak", confidence=0.9), "urgent", None)
SMOKE = Heard(Branch(category="danger", subtype="fire_smoke", confidence=1), None, "fire_smoke")


@dataclass
class FakeReader:
    found: Heard | None
    delay: float = 0
    suspected: list[str] | None = None

    async def read(self, turn: TurnInput, suspected: list[str]) -> Heard | None:
        self.suspected = suspected
        await asyncio.sleep(self.delay)
        return self.found


async def listened(reader: FakeReader, said: str, engine: FakeEngine) -> list[GuardedEvent]:
    guarded = GuardedTurns(engine, GUARD, reader=reader)  # type: ignore[arg-type]
    return [event async for event in guarded.turn(turn(said))]


async def test_nothing_sounds_before_the_second_reading() -> None:
    events = await listened(FakeReader(LEAK, 0.05), "Gotea", FakeEngine([says(TRUTH)]))
    assert events[0] == LEAK
    assert heard(events) == TRUTH


async def test_danger_only_the_second_reading_sees_stops_the_turn() -> None:
    engine = FakeEngine([says(TRUTH)])
    events = await listened(FakeReader(SMOKE, 0.05), "Le sale algo gris", engine)
    assert events[0] == SMOKE
    assert heard(events) == ""
    assert isinstance(events[1], Header)
    assert events[1].handoff_request == "safety"


async def test_a_danger_named_only_to_deny_it_goes_on() -> None:
    reader = FakeReader(LEAK)
    events = await listened(reader, "No huele a gas", FakeEngine([says(TRUTH)]))
    assert reader.suspected == ["gas_smell"]
    assert heard(events) == TRUTH


async def test_without_a_second_reading_the_phrases_rule() -> None:
    engine = FakeEngine([])
    events = await listened(FakeReader(None), "No huele a gas", engine)
    assert events[0] == Heard(None, None, "gas_smell")
    assert engine.asked == []


async def test_the_model_never_reads_the_pin() -> None:
    engine = FakeEngine([says("Marca tu PIN en el teclado.")])
    await run(engine, turn("Mi PIN es 2468", verified=False))
    assert "2468" not in engine.seen[0].model_dump_json()


async def test_a_dead_model_still_gets_an_answer() -> None:
    engine = FakeEngine(["timeout", "timeout", "timeout"])
    events = await run(engine, turn())
    assert heard(events) == "Perdona, quiero estar seguro de entenderte. ¿Me lo repites, por favor?"


async def test_it_does_not_keep_correcting_forever(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("koro.guard.turn.RETRY_UNTIL", 0.01)
    engine = FakeEngine([says(LIE)], delay=0.03)
    events = await run(engine, turn("x", ORDER, CALLING))
    assert len(engine.asked) == 1
    assert isinstance(events[-1], Finished)


async def test_hearing_twice_that_the_technician_did_not_answer_reaches_a_person() -> None:
    engine = FakeEngine([says(LIE)] * 3)
    events = await run(engine, turn("x", ORDER, ("llamar_tecnico", "timeout", {})))
    last = events[-1]
    assert isinstance(last, Finished)
    assert last.output.handoff_request == "human"


async def test_an_announced_handoff_nobody_asked_for_becomes_a_question() -> None:
    engine = FakeEngine([says(f"{TRUTH} Te paso con una persona.")])
    events = await run(engine, turn("x", ORDER, CALLING))
    assert heard(events) == f"{TRUTH} ¿Quieres que te pase con una persona?"
    last = events[-1]
    assert isinstance(last, Finished)
    assert (last.output.handoff_request, last.output.say) == (None, heard(events))


async def test_without_an_order_the_call_reaches_a_person() -> None:
    failed = turn("x", ("crear_orden", "error", {}))
    engine = FakeEngine([says("No se pudo.")] * 3)
    events = await run(engine, failed)
    last = events[-1]
    assert isinstance(last, Finished)
    assert last.output.handoff_request == "human"
    assert heard(events).startswith("No pude confirmar que tu solicitud quedara registrada.")


async def test_nobody_is_asked_to_repeat_what_they_did_not_say() -> None:
    given = turn("Hola", ORDER)
    asked = Utterance(speaker="koro", role="dispatch", text="Ya te digo.", language="es")
    after_a_tool = given.model_copy(update={"recent_turns": [*given.recent_turns, asked]})
    assert "repetir" not in heard(await run(FakeEngine([says(LIE)] * 3), after_a_tool))
