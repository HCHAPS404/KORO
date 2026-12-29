"""Turno adelantado y frases fijas. RNF-01."""

import asyncio
from typing import Any

import pytest
from test_specialists import (
    BUILDINGS,
    CAPABLE,
    FAST,
    PACK,
    FakeClaude,
    Reply,
    collect,
    engine,
    kinds,
    output,
    turn,
)

from koro.contracts import ToolOutcome, ToolResult, TurnInput, Utterance
from koro.specialists import EarlyTurn, Failed, Finished, Header, Sentence, TurnEvent, Waiting
from koro.specialists.fixed import fixed_phrases
from koro.specialists.prompt import NAMES

pytestmark = pytest.mark.anyio


@pytest.fixture(scope="module")
def anyio_backend() -> str:
    return "asyncio"


def said(text: str, **changes: Any) -> TurnInput:
    return turn(recent_turns=[Utterance(speaker="caller", text=text, language="es")], **changes)


async def confirm(early: EarlyTurn, request: TurnInput) -> list[TurnEvent]:
    return [event async for event in early.confirm(request)]


async def test_a_ready_draft_sounds_at_once_and_is_not_paid_twice() -> None:
    claude = FakeClaude({FAST: Reply(delay=0.2)})
    early = EarlyTurn(engine(claude, quick=True))
    early.prepare(said("Me cae agua del techo"), settle=0)
    await asyncio.sleep(0.6)
    start = asyncio.get_running_loop().time()
    events = await confirm(early, said("Me cae agua del techo."))
    assert asyncio.get_running_loop().time() - start < 0.1
    assert kinds(events) == [Header, Sentence, Sentence, Finished]
    assert len(claude.requests) == 1


async def test_a_draft_halfway_keeps_going() -> None:
    claude = FakeClaude({FAST: Reply(gap=0.02)})
    early = EarlyTurn(engine(claude))
    early.prepare(said("hola"), settle=0)
    await asyncio.sleep(0.1)
    assert kinds(await confirm(early, said("hola"))) == [Header, Sentence, Sentence, Finished]
    assert len(claude.requests) == 1


@pytest.mark.parametrize(
    ("heard", "final"),
    [
        ("Sí, está bien", "Sí, está bien, pero no pueden entrar"),
        ("Ya viene", "¿Ya viene?"),
        ("Puedo salir", "No puedo salir"),
    ],
)
async def test_a_draft_of_something_else_never_sounds(heard: str, final: str) -> None:
    claude = FakeClaude({FAST: Reply()})
    early = EarlyTurn(engine(claude))
    early.prepare(said(heard), settle=0)
    await asyncio.sleep(0.1)
    claude.replies[FAST] = Reply(output(say="Otra respuesta."))
    events = await confirm(early, said(final))
    assert [e for e in events if isinstance(e, Sentence)] == [Sentence("Otra respuesta.")]


async def test_a_change_in_the_case_discards_the_draft() -> None:
    claude = FakeClaude({FAST: Reply()})
    early = EarlyTurn(engine(claude))
    early.prepare(said("hola"), settle=0)
    await asyncio.sleep(0.1)
    await confirm(early, said("hola", manual_step="notify"))
    assert len(claude.requests) == 2


async def test_only_a_steady_transcript_starts_a_draft() -> None:
    claude = FakeClaude({FAST: Reply()})
    early = EarlyTurn(engine(claude))
    for text in ("me", "me cae", "me cae agua"):
        early.prepare(said(text))
        await asyncio.sleep(0.02)
    await asyncio.sleep(0.3)
    assert len(claude.requests) == 1


async def test_drafts_per_turn_are_limited() -> None:
    claude = FakeClaude({FAST: Reply()})
    early = EarlyTurn(engine(claude))
    for number in range(6):
        early.prepare(said(f"frase {number}"), settle=0.01)
        await asyncio.sleep(0.05)
    assert len(claude.requests) == 3
    events = await confirm(early, said("frase 5"))  # Sin borrador, el turno sale igual.
    assert isinstance(events[-1], Finished)


async def test_a_draft_never_pays_the_backup_before_confirming() -> None:
    claude = FakeClaude({FAST: Reply(delay=3), CAPABLE: Reply(output(say="Sigo aquí."))})
    early = EarlyTurn(engine(claude, quick=True))
    early.prepare(said("hola"), settle=0)
    await asyncio.sleep(0.5)
    assert [r["model"] for r in claude.requests] == [FAST]
    events = await confirm(early, said("hola"))
    assert kinds(events) == [Waiting, Header, Sentence, Finished]
    assert [r["model"] for r in claude.requests] == [FAST, CAPABLE]


async def test_a_failed_draft_goes_unnoticed() -> None:
    claude = FakeClaude({FAST: Reply(status=529)})
    early = EarlyTurn(engine(claude))
    early.prepare(said("hola"), settle=0)
    await asyncio.sleep(0.1)
    claude.replies[FAST] = Reply()
    events = await confirm(early, said("hola"))
    assert kinds(events) == [Header, Sentence, Sentence, Finished]


async def test_a_draft_that_breaks_while_sounding_ends_in_failure() -> None:
    claude = FakeClaude({FAST: Reply(output()[:-30], gap=0.02, stop="max_tokens")})
    early = EarlyTurn(engine(claude))
    early.prepare(said("hola"), settle=0)
    await asyncio.sleep(0.1)
    events = await confirm(early, said("hola"))
    assert Sentence("Entiendo.") in events
    assert isinstance(events[-1], Failed)


async def test_hanging_up_or_interrupting_cuts_the_request() -> None:
    claude = FakeClaude({FAST: Reply(gap=0.05)})
    early = EarlyTurn(engine(claude))
    early.prepare(said("hola"), settle=0)
    await asyncio.sleep(0.1)
    await early.cancel()
    early.prepare(said("hola"), settle=0)
    await asyncio.sleep(0.1)
    events = early.confirm(said("hola"))
    assert isinstance(await anext(events), Header)
    await events.aclose()
    await asyncio.sleep(0.05)
    assert claude.closed == [FAST, FAST]


# Frases fijas


def known(value: bool = True) -> list[ToolOutcome]:
    result = ToolResult(status="ok", verified=True, data={"known": value})
    return [ToolOutcome(tool="buscar_cliente", result=result)]


async def test_the_greeting_does_not_call_the_model() -> None:
    claude = FakeClaude({})
    events = await collect(engine(claude), turn("reception", "greet", recent_turns=[]))
    assert kinds(events) == [Header, Sentence, Sentence, Finished]
    done = events[-1]
    assert isinstance(done, Finished)
    assert (done.model, done.output.next_step) == ("fixed", "understand")
    assert not claude.requests


def pin_turn(**changes: Any) -> TurnInput:
    searching = Utterance(speaker="koro", role="reception", text="Reviso.", language="es")
    request = turn("reception", "verify", recent_turns=[searching], tool_results=known())
    case = request.case.model_copy(update={"verified": False})
    return request.model_copy(update={"case": case} | changes)


async def test_the_pin_is_asked_without_the_model() -> None:
    claude = FakeClaude({})
    events = await collect(engine(claude), pin_turn())
    assert "PIN" in "".join(e.text for e in events if isinstance(e, Sentence))
    assert not claude.requests


async def test_the_model_answers_when_there_is_something_to_answer() -> None:
    """Por ejemplo, si justo entonces la persona dice que huele a gas."""
    claude = FakeClaude({FAST: Reply(output(next_step="verify"))})
    asked = fixed_phrases((BUILDINGS / "manuals" / "reception.md").read_text("utf-8"))
    repeated = Utterance(
        speaker="koro", role="reception", text=asked["verify"]["es"], language="es"
    )
    spoke = Utterance(speaker="caller", text="Huele a gas", language="es")
    requests = [
        pin_turn(recent_turns=[spoke]),
        pin_turn(tool_results=known(False)),
        pin_turn(recent_turns=[repeated]),
    ]
    for request in requests:
        await collect(engine(claude), request)
    assert len(claude.requests) == len(requests)


async def test_fixed_phrases_exist_in_every_language() -> None:
    found: dict[str, dict[str, str]] = {}
    for item in PACK.manifest.specialists:
        text = (BUILDINGS / "manuals" / item.manual).read_text("utf-8")
        found |= fixed_phrases(text)
        assert text.count("Frase fija:") == len(fixed_phrases(text))
    assert found.keys() == {"greet", "verify", "introduce"}
    assert all(phrases.keys() == set(NAMES) for phrases in found.values())
