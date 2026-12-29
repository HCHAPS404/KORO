"""El director con la puerta y los servidores simulados de verdad; solo el modelo es de guion."""

import asyncio
import json
from collections.abc import AsyncGenerator, AsyncIterator, Callable, Sequence
from contextlib import AsyncExitStack
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest

from koro.contracts import Branch, CaseFile, KoroEvent, TurnInput, TurnOutput
from koro.contracts.case import CallerRef, VoiceChoice
from koro.contracts.common import Language, Pace
from koro.director import Director, EarlyBrain, Settings
from koro.director.phrases import FILLERS, PHRASES, clearly_no, is_filler, phrase
from koro.guard import Guard, GuardedTurns
from koro.mcp_mocks import Script, World, connect, load_seed
from koro.memory import LocalStore, Remembered
from koro.memory.history import PastCase
from koro.packs import PACKS_DIR, load_pack
from koro.relay_sim import Reply, ScriptedBrain
from koro.specialists import EarlyTurn, Failed, Finished, Header, Sentence, TurnEvent, Waiting
from koro.specialists.engine import DEFAULTS
from koro.specialists.prompt import build_turn
from koro.tools import MemoryLedger
from koro.understanding import Heard, Reading
from koro.voice import voice_request

pytestmark = pytest.mark.anyio

BUILDINGS = PACKS_DIR / "buildings"
PACK = load_pack(BUILDINGS)
SAY = {item.id: item.say for item in PACK.safety}
LEAK = {
    "leak_source": "techo",
    "still_flowing": True,
    "near_electricity": False,
    "entry_allowed": True,
}
PROBLEM = "me está entrando agua por el techo y no hay enchufes cerca"
FAST = Settings(pin_pause=0.05, hold_after=60, chars_per_second=1e6, check_every=0.02)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


class FakeLine:
    def __init__(self) -> None:
        self.said: list[str] = []
        self.voices: list[str] = []
        self.paces: list[Pace] = []
        self.handoff: dict[str, str] | None = None
        self.fixed: list[str] = []
        """Lo que no se puede interrumpir."""

    async def say(self, text: str, *, last: bool, interruptible: bool = True) -> None:
        if text.strip():
            self.said.append(text.strip())
        if not interruptible:
            self.fixed.append(text.strip())

    async def speak_as(self, language: Language, voice_id: str, pace: Pace) -> None:
        self.voices.append(voice_id)
        self.paces.append(pace)

    async def end(self, handoff: dict[str, str]) -> None:
        self.handoff = handoff


class FakeUnderstanding:
    """Ubica por una palabra; lo demás no encaja en nada."""

    def __init__(self) -> None:
        self.danger: dict[str, str] = {}
        self.branch: Branch | None = None
        """Si está, todo encaja ahí."""

    def read(self, text: str) -> Reading:
        if any(word in text for word in self.danger):
            return Reading(None, None, 0.9)
        if self.branch:
            return Reading(self.branch, "routine", 0.0)
        if "techo" in text:
            branch = Branch(category="water", subtype="ceiling_leak", confidence=0.9)
            return Reading(branch, "urgent", 0.0)
        return Reading(None, None, 0.0)

    def probabilities(self, texts: Sequence[str]) -> list[dict[str, float]]:
        found = {leaf: 0.6 for word, leaf in self.danger.items() if word in texts[0]}
        return [{"repair_visit": 0.3, "none": 0.1} | found]


class Call:
    def __init__(self, director: Director, line: FakeLine, brain: Any, world: World) -> None:
        self.director, self.line, self.brain, self.world = director, line, brain, world
        self.understanding = FakeUnderstanding()
        self.events: list[KoroEvent] = []
        self.ledger = MemoryLedger()
        self.store = LocalStore()

    async def say(self, text: str, language: str = "es", final: bool = True) -> None:
        await self.director.heard(text, language, final=final)

    async def press(self, digits: str) -> None:
        for digit in digits:
            await self.director.digit(digit)

    async def until(self, ready: Callable[[], Any]) -> None:
        async with asyncio.timeout(5):
            while not ready():
                await asyncio.sleep(0.005)

    async def hears(self, text: str) -> None:
        await self.until(lambda: any(text in said for said in self.line.said))

    @property
    def case(self) -> CaseFile:
        return self.director.case

    def orders(self) -> int:
        return len(self.world.orders) - len(self.world.seed.orders)


type Start = Callable[..., Any]


@pytest.fixture
async def start() -> AsyncIterator[Start]:
    async with AsyncExitStack() as stack:

        async def make(
            replies: Sequence[TurnOutput] = (),
            *,
            brain: Any = None,
            script: Script | None = None,
            settings: Settings = FAST,
            caller: str = "caller_4b",
            pack_id: str = "buildings",
            leaf: tuple[str, str] | None = None,
            before: Call | None = None,
            past: Remembered | None = None,
        ) -> Call:
            folder = PACKS_DIR / pack_id
            quick = {"technician_seconds": 0.05, "sms_seconds": 0.02, "human_seconds": 0.05}
            world = World(load_seed(folder), (script or Script()).model_copy(update=quick))
            if before:
                await before.director.close()
                world = before.world
            servers = await stack.enter_async_context(connect(world))
            line = FakeLine()
            store = before.store if before else LocalStore()
            ledger = before.ledger if before else MemoryLedger()
            case = CaseFile(
                case_id=uuid4(),
                pack_id=pack_id,
                pack_version="0.1.0",
                caller=CallerRef(caller_id=caller),
                language="es",
                voice=VoiceChoice(voice_id="v", reason="prueba"),
            )
            understanding = FakeUnderstanding()
            if leaf:
                understanding.branch = Branch(category=leaf[0], subtype=leaf[1], confidence=0.9)
            events: list[KoroEvent] = []
            brain = brain or ScriptedBrain(replies)
            director = Director(
                load_pack(folder), folder, case, line, brain, understanding, servers,
                ledger, store=store,
                settings=settings, emit=events.append,
            )  # fmt: skip
            call = Call(director, line, brain, world)
            call.ledger, call.store = ledger, store
            call.understanding, call.events = understanding, events
            running = asyncio.create_task(director.run())

            async def stop() -> None:
                running.cancel()
                await asyncio.gather(running, return_exceptions=True)
                await director.close()

            stack.push_async_callback(stop)
            if before:
                saved = await store.get(before.case.case_id)
                assert saved
                await director.resume(saved)
            else:
                await director.start(past)
            return call

        yield make


ORDER = [
    Reply("Marca tu PIN.", "verify"),
    Reply("Te paso con Marco.", "handoff", handoff="dispatch"),
    Reply(
        "Agua por el techo, sigue cayendo y pueden entrar. ¿Está bien?",
        "confirm_order",
        fields=LEAK,
    ),
    Reply("Creo la orden.", "create_order", action="crear_orden"),
    Reply("Llamo al técnico.", "call_technician", action="llamar_tecnico"),
]


async def reach_dispatch(call: Call) -> None:
    await call.say(PROBLEM)
    await call.hears("Marca tu PIN.")
    await call.press("2468#")
    await call.hears("¿Está bien?")
    await call.say("sí, está bien")


# El caso completo


async def test_leak_is_only_done_when_everything_is_verified(start: Start) -> None:
    call = await start(
        [
            *ORDER,
            Reply("Aceptó. Te escribo.", "notify", action="enviar_sms"),
            Reply("Listo.", "close"),
        ]
    )
    assert "asistente virtual" in call.line.said[0]
    await reach_dispatch(call)
    await call.hears("Aceptó.")
    assert call.case.task_status == "open"
    await call.hears("Listo.")

    assert call.case.task_status == "verified_done"
    assert {a.tool for a in call.case.actions if a.verified} >= {
        "crear_orden", "llamar_tecnico", "enviar_sms",
    }  # fmt: skip
    assert call.case.fields["unit"].source == "tool"
    assert [h.to for h in call.case.handoffs] == ["dispatch"]
    marco = next(rule.voice_id for rule in PACK.voices if rule.role == "dispatch")
    assert call.line.voices == [marco]


async def test_specialist_sees_the_result_before_talking_about_it(start: Start) -> None:
    call = await start([*ORDER, Reply("No pudo venir.", "call_technician")],
                       script=Script(technician="rejects"))  # fmt: skip
    await reach_dispatch(call)
    await call.hears("No pudo venir.")
    last: TurnInput = call.brain.inputs[-1]
    result = last.tool_results[-1]
    assert (result.tool, result.result.status) == ("llamar_tecnico", "error")
    assert call.case.task_status == "open"


async def test_retry_from_another_step_does_not_repeat_the_order(start: Start) -> None:
    again = Reply("Lo intento de nuevo.", "call_technician", action="crear_orden")
    call = await start([*ORDER[:4], again, Reply("Ya está.", "close")])
    await reach_dispatch(call)
    await call.hears("Ya está.")
    assert call.orders() == 1


# Guardia, confirmación y segunda lectura


class ScriptedEngine(ScriptedBrain):
    """El guion en el lugar del motor, para pasarlo por la guardia de verdad."""

    async def turn(self, turn: TurnInput, **_: Any) -> AsyncGenerator[TurnEvent]:
        async for event in super().turn(turn):
            yield event

    def local_time(self) -> datetime:
        return datetime(2027, 1, 4, 21, 30, tzinfo=UTC)


def guarded(engine: Any, reader: Any = None) -> EarlyBrain:
    turns = GuardedTurns(engine, Guard(PACK, BUILDINGS), reader=reader)
    return EarlyBrain(turns, EarlyTurn(engine))


async def test_done_is_not_said_before_it_is(start: Start) -> None:
    engine = ScriptedEngine([
        *ORDER[:3],
        Reply("Listo, la orden quedó creada.", "create_order", action="crear_orden"),
        Reply("Voy a crear la orden.", "create_order", action="crear_orden"),
        Reply("La orden quedó creada.", "call_technician"),
    ])  # fmt: skip
    call = await start(brain=guarded(engine))
    await reach_dispatch(call)
    await call.hears("La orden quedó creada.")
    said = call.line.said
    assert "Listo" not in " ".join(said)
    assert said.index("Voy a crear la orden.") < said.index("La orden quedó creada.")
    assert call.orders() == 1
    blocked = next(event for event in call.events if event.kind == "blocked")
    assert "order_created" in blocked.payload["reasons"]
    assert "quedó" not in blocked.model_dump_json()


async def test_a_forgotten_field_is_asked_and_not_invented(start: Start) -> None:
    partial = {name: value for name, value in LEAK.items() if name != "still_flowing"}
    call = await start([
        *ORDER[:2],
        Reply("Agua por el techo y pueden entrar. ¿Está bien?", "confirm_order", fields=partial),
        ORDER[3],
        Reply("¿Sigue cayendo agua?", "complete_fields"),
        Reply("Sigue cayendo por el techo. ¿Creo la orden?", "confirm_order",
              fields={"still_flowing": True}),
        ORDER[3],
        Reply("Quedó.", "call_technician"),
    ])  # fmt: skip
    await reach_dispatch(call)
    await call.hears("¿Sigue cayendo agua?")
    denied = call.brain.inputs[-1].tool_results[-1].result
    assert (denied.status, denied.data["fields"]) == ("denied", ["still_flowing"])
    assert call.orders() == 0
    await call.say("sí, sigue cayendo")
    await call.hears("¿Creo la orden?")
    await call.say("sí")
    await call.hears("Quedó.")
    assert call.orders() == 1


async def test_the_model_cannot_confirm_for_the_caller(start: Start) -> None:
    eager = Reply("Creo la orden.", "create_order", action="crear_orden", fields=LEAK,
                  confirmed=True)  # fmt: skip
    call = await start([*ORDER[:2], eager, Reply("¿Me confirmas los datos?", "confirm_order")])
    await call.say(PROBLEM)
    await call.hears("Marca tu PIN.")
    await call.press("2468#")
    await call.hears("¿Me confirmas los datos?")
    assert call.orders() == 0


class ReadingBrain(ScriptedBrain):
    """Como la guardia con la segunda lectura: avisa lo que oyó antes de hablar."""

    def __init__(self, heard: Heard) -> None:
        super().__init__([Reply("Entiendo.", "understand")])
        self.heard = heard

    async def turn(self, turn: TurnInput) -> AsyncGenerator[Any]:
        yield Waiting()
        yield self.heard
        async for event in super().turn(turn):
            yield event


async def test_second_reading_starts_the_protocol(start: Start) -> None:
    call = await start(brain=ReadingBrain(Heard(None, None, "gas_smell")))
    await call.say("la estufa silba desde ayer")
    await call.until(lambda: call.line.handoff)
    assert call.line.fixed == [SAY["gas_smell"]["es"]]
    assert "Entiendo." not in call.line.said


async def test_second_reading_corrects_the_situation(start: Start) -> None:
    lockout = Branch(category="access", subtype="lockout", confidence=0.8)
    call = await start(brain=ReadingBrain(Heard(lockout, "urgent", None)))
    await call.say(PROBLEM)
    await call.hears("Entiendo.")
    assert call.case.branch == lockout


async def test_a_field_can_be_the_danger(start: Start) -> None:
    wet = Reply("Entiendo.", "protect", fields={"near_electricity": True})
    call = await start([*ORDER[:2], wet])
    await call.say(PROBLEM)
    await call.hears("Marca tu PIN.")
    await call.press("2468#")
    await call.until(lambda: call.line.handoff)
    assert call.line.handoff["reason"] == "electric_hazard"


# Adelantar el turno


class ThinkingEngine(ScriptedEngine):
    """Tarda en contestar, como Claude, y arma la petición que compara `EarlyTurn`."""

    settings = DEFAULTS

    def message(self, turn: TurnInput, now: datetime) -> str:
        return build_turn(PACK, turn, now)

    async def turn(self, turn: TurnInput, **_: Any) -> AsyncGenerator[TurnEvent]:
        self.inputs.append(turn)
        await asyncio.sleep(0.3)
        for event in (
            Header(1, None, None, "guion"),
            Sentence("¿Desde cuándo?"),
            Finished(Reply("¿Desde cuándo?", "understand"), "guion", 0, 0, 0, 0, 0),
        ):
            yield event


class SlowReader:
    def __init__(self, danger: str | None = None) -> None:
        self.texts: list[str] = []
        self.danger = danger

    async def read(self, turn: TurnInput, suspected: list[str]) -> Heard:
        self.texts.append(turn.recent_turns[-1].text)
        await asyncio.sleep(0.3)
        return Heard(None, None, self.danger)


async def test_the_answer_is_ready_when_the_caller_finishes(start: Start) -> None:
    engine, reader = ThinkingEngine(()), SlowReader()
    call = await start(brain=guarded(engine, reader))
    await call.until(lambda: call.case.actions)  # Ya buscó el número.
    before = call.case
    await call.say("me está", final=False)
    await call.say(PROBLEM, final=False)
    await asyncio.sleep(0.6)
    assert len(call.line.said) == 1  # Solo el saludo.
    assert call.case.branch == before.branch
    began = asyncio.get_running_loop().time()
    await call.say(PROBLEM.capitalize() + ".")
    await call.hears("¿Desde cuándo?")
    assert asyncio.get_running_loop().time() - began < 0.2
    assert (len(engine.inputs), len(reader.texts)) == (1, 1)


async def test_a_draft_for_other_words_is_never_heard(start: Start) -> None:
    engine, reader = ThinkingEngine(()), SlowReader()
    call = await start(brain=guarded(engine, reader))
    await call.say(PROBLEM, final=False)
    await asyncio.sleep(0.25)
    await call.say(PROBLEM + " y no para")
    await call.hears("¿Desde cuándo?")
    assert engine.inputs[-1].recent_turns[-1].text.endswith("no para")
    assert reader.texts[-1].endswith("no para")
    assert call.line.said.count("¿Desde cuándo?") == 1


async def test_danger_heard_ahead_still_wins(start: Start) -> None:
    call = await start(brain=guarded(ThinkingEngine(()), SlowReader("gas_smell")))
    said = "la estufa silba desde ayer"
    await call.say(said, final=False)
    await asyncio.sleep(0.6)
    assert call.case.safety_flag is None
    await call.say(said)
    await call.until(lambda: call.line.handoff)
    assert call.line.fixed == [SAY["gas_smell"]["es"]]
    assert "¿Desde cuándo?" not in call.line.said


# PIN


async def test_no_pin_no_dispatch(start: Start) -> None:
    call = await start([Reply("Te paso con Marco.", "handoff", handoff="dispatch")])
    await call.say(PROBLEM)
    await call.hears(phrase("ask_pin", "es"))
    assert "Te paso con Marco." not in call.line.said
    assert call.case.active_specialist == "reception"
    assert not call.case.handoffs[0].approved


async def test_pin_is_accepted_after_a_pause_and_never_leaves_the_gate(start: Start) -> None:
    call = await start([Reply("Gracias.", "handoff")])
    await call.press("2468")
    await call.hears("Gracias.")
    assert call.case.verified
    everything = "".join(e.model_dump_json(include={"payload"}) for e in call.events)
    assert "2468" not in everything + json.dumps(call.brain.inputs[0].model_dump(mode="json"))


async def test_two_wrong_pins_go_to_a_person(start: Start) -> None:
    call = await start([Reply("No coincide. Intenta otra vez.", "verify")])
    await call.press("1111#")
    await call.hears("No coincide.")
    await call.press("2222#")
    await call.until(lambda: call.line.handoff)
    assert phrase("to_human", "es") in call.line.said
    assert not call.case.verified
    assert call.case.task_status == "handed_to_human"


# Seguridad


async def test_danger_in_a_partial_starts_the_protocol(start: Start) -> None:
    call = await start()
    await call.say("y además huele a gas", final=False)
    assert call.line.fixed == [SAY["gas_smell"]["es"]]
    await call.until(lambda: call.line.handoff)
    assert call.line.handoff["reason"] == "gas_smell"
    assert call.case.effective_urgency == "emergency"
    assert call.case.task_status == "handed_to_human"
    assert call.brain.inputs == []


async def test_danger_is_heard_in_the_other_language(start: Start) -> None:
    call = await start()
    await call.say("I smell gas", "es", final=False)
    assert call.line.fixed == [SAY["gas_smell"]["en"]]
    await call.say("I smell gas in my kitchen", "en")
    assert len(call.line.voices) == 1


async def test_emergency_never_hangs_up_without_a_person(start: Start) -> None:
    call = await start(script=Script(human="no_answer"))
    await call.say("hay fuego en la cocina")
    await call.until(lambda: len(call.line.fixed) == 2)
    assert call.line.handoff is None
    await call.say("fue un error, sigamos con mi orden")
    await call.until(lambda: len(call.line.fixed) == 3)
    assert set(call.line.fixed) == {SAY["fire_smoke"]["es"]}
    assert call.brain.inputs == []


async def test_likely_danger_is_asked_and_not_assumed(start: Start) -> None:
    call = await start([Reply("¿Qué ves?", "understand")])
    call.understanding.danger = {"raro": "gas_smell"}
    await call.say("hay un olor raro en la cocina")
    await call.hears(phrase("danger_check", "es"))
    assert call.case.safety_flag is None
    await call.say("no, nada de eso")
    await call.hears("¿Qué ves?")
    assert call.case.branch.subtype == "repair_visit"


@pytest.mark.parametrize("answer", ["sí, creo que sí", "no sé", "¿cómo dice?"])
async def test_anything_but_a_clear_no_is_danger(start: Start, answer: str) -> None:
    call = await start()
    call.understanding.danger = {"raro": "gas_smell"}
    await call.say("hay un olor raro en la cocina")
    await call.say(answer)
    assert call.case.safety_flag.trigger_id == "gas_smell"


async def test_specialist_can_start_the_protocol(start: Start) -> None:
    call = await start([Reply("Vamos por partes.", "understand", handoff="safety")])
    call.understanding.danger = {"silba": "gas_smell"}
    await call.say("la estufa silba")
    await call.until(lambda: call.line.handoff)
    assert call.line.handoff["reason"] == "gas_smell"


async def test_danger_wins_while_a_tool_is_running(start: Start) -> None:
    call = await start(ORDER, script=Script(technician="no_answer"))
    await reach_dispatch(call)
    await call.hears("Llamo al técnico.")
    await call.say("ahora sale humo del techo")
    await call.until(lambda: call.line.handoff)
    assert call.line.handoff["reason"] == "fire_smoke"
    assert len(call.brain.inputs) == len(ORDER)


# Interrupciones y fallos


class SlowBrain(ScriptedBrain):
    """Dice una frase y se queda pensando hasta que lo cortan. La segunda vez termina."""

    async def turn(self, turn: TurnInput) -> AsyncGenerator[TurnEvent]:
        self.inputs.append(turn)
        yield Sentence("Primera frase." if len(self.inputs) == 1 else "Segunda respuesta.")
        await asyncio.sleep(60)


async def test_talking_over_koro_keeps_only_what_sounded(start: Start) -> None:
    call = await start(brain=SlowBrain(()))
    await call.say(PROBLEM)
    await call.hears("Primera frase.")
    await call.director.interrupted("Primera")
    await call.say("espera, es otra cosa")
    await call.hears("Segunda respuesta.")
    turns = call.brain.inputs[-1].recent_turns
    assert (turns[-2].text, turns[-2].interrupted) == ("Primera", True)
    assert turns[-1].text == "espera, es otra cosa"


class BrokenBrain(ScriptedBrain):
    async def turn(self, turn: TurnInput) -> AsyncGenerator[TurnEvent]:
        yield Failed("timeout")


class CrashingBrain(ScriptedBrain):
    async def turn(self, turn: TurnInput) -> AsyncGenerator[TurnEvent]:
        raise RuntimeError
        yield


@pytest.mark.parametrize("brain", [BrokenBrain(()), CrashingBrain(())])
async def test_a_failure_is_never_silence(start: Start, brain: Any) -> None:
    call = await start(brain=brain)
    await call.say(PROBLEM)
    await call.hears(phrase("repeat", "es"))
    await call.say(PROBLEM)
    await call.until(lambda: call.line.handoff)
    assert phrase("to_human", "es") in call.line.said


async def test_nobody_answers_and_the_call_goes_on(start: Start) -> None:
    call = await start(
        [Reply("Busco a alguien.", "understand", handoff="human"), Reply("Claro.", "understand")],
        script=Script(human="no_answer"),
    )
    await call.say("quiero hablar con una persona")
    await call.hears(phrase("no_human", "es"))
    await call.say("bueno, sigamos")
    await call.hears("Claro.")
    assert call.line.handoff is None


class HesitantBrain(ScriptedBrain):
    """Avisa que tarda antes de cada respuesta."""

    async def turn(self, turn: TurnInput) -> AsyncGenerator[TurnEvent]:
        yield Waiting()
        await asyncio.sleep(0.05)
        async for event in super().turn(turn):
            yield event


async def test_fillers_do_not_repeat_in_every_turn(start: Start) -> None:
    call = await start(brain=HesitantBrain([Reply(f"Van {n}.", "understand") for n in range(4)]))
    for turn in range(4):
        await call.say("aquí sigo")
        await call.hears(f"Van {turn}.")
    fillers = [text for text in call.line.said if is_filler(text)]
    assert fillers == list(FILLERS["es"][:2])


async def test_a_long_wait_is_filled_even_twice_in_a_row(start: Start) -> None:
    settings = replace(FAST, filler_again=0.01)
    call = await start(
        brain=HesitantBrain([Reply(f"Van {n}.", "understand") for n in range(2)]),
        settings=settings,
    )
    for turn in range(2):
        await call.say("aquí sigo")
        await call.hears(f"Van {turn}.")
    assert sum(is_filler(text) for text in call.line.said) == 2


async def test_long_waits_are_not_silent(start: Start) -> None:
    settings = Settings(hold_after=0.05, chars_per_second=1e6, check_every=0.02)
    call = await start(ORDER, script=Script(technician="no_answer"), settings=settings)
    call.world.script.technician_seconds = 60
    await reach_dispatch(call)
    await call.hears(phrase("hold", "es"))


# Idioma


async def test_language_changes_with_a_real_sentence(start: Start) -> None:
    call = await start([Reply("Ok.", "understand"), Reply("Got it.", "understand")])
    await call.say("ok", "en")
    await call.hears("Ok.")
    assert call.case.language == "es"
    await call.say("water is coming in", "en")
    await call.hears("Got it.")
    assert call.case.language == "en"
    assert len(call.line.voices) == 1


async def test_each_specialist_can_use_its_own_model(start: Start) -> None:
    settings = Settings(tiers={"dispatch": "capable"}, chars_per_second=1e6, check_every=0.02)
    call = await start(ORDER, settings=settings)
    await reach_dispatch(call)
    await call.hears("Llamo al técnico.")
    tiers = [(turn.specialist, turn.model_tier) for turn in call.brain.inputs]
    assert tiers[0] == ("reception", "fast")
    assert tiers[-1] == ("dispatch", "capable")


async def test_two_words_are_enough_the_first_time(start: Start) -> None:
    call = await start([Reply("Go on.", "understand")] * 2)
    await call.say("good evening", "en")
    await call.hears("Go on.")
    assert call.case.language == "en"
    await call.say("sí, claro", "es")  # Después, dos palabras sueltas no bastan.
    await call.until(lambda: len(call.brain.inputs) == 2)
    assert call.case.language == "en"


def test_phrases_cover_every_pack_language() -> None:
    for folder in PACKS_DIR.glob("*/pack.yaml"):
        for language in load_pack(folder.parent).manifest.languages:
            assert all(language in options for options in PHRASES.values())
            assert language in FILLERS


@pytest.mark.parametrize(
    ("said", "expected"),
    [("No.", True), ("no, todo bien", True), ("Nope", True), ("no sé", False),
     ("No, I'm not sure", False), ("sí", False), ("nosotros creemos que sí", False)],
)  # fmt: skip
def test_clear_no(said: str, expected: bool) -> None:
    assert clearly_no(said) is expected


# Otros sectores


async def test_a_report_needs_no_pin(start: Start) -> None:
    pothole = {"location": "Harbor Road 9", "problem": "un bache"}
    call = await start(
        [
            Reply("Te paso con Hugo.", "handoff", handoff="registry"),
            Reply("Un bache en Harbor Road 9. ¿Está bien?", "confirm_report", fields=pothole),
            Reply("Lo registro.", "create_report", action="crear_reporte"),
            Reply("Te mando el número.", "notify", action="enviar_sms"),
            Reply("Quedó recibido.", "close"),
        ],
        pack_id="municipal",
        leaf=("streets", "pothole"),
        caller="caller_new",
    )
    await call.press("2468#")  # Aquí nadie verifica un PIN: no pasa nada.
    await call.say("hay un bache enorme en Harbor Road 9")
    await call.hears("¿Está bien?")
    await call.say("sí, está bien")
    await call.hears("Quedó recibido.")
    assert call.case.task_status == "verified_done"
    assert not call.case.verified
    assert not any("PIN" in said for said in call.line.said)
    assert "buscar_cliente" not in {item.tool for item in call.case.actions}


async def test_the_one_who_reads_the_account_checks_the_pin(start: Start) -> None:
    call = await start(
        [
            Reply("Te paso con Julia.", "handoff", handoff="agenda"),
            Reply("Verifico tu cuenta.", "verify", action="buscar_cliente"),
            Reply("Marca tu PIN.", "verify"),
            Reply("La reviso.", "read_account", action="consultar_cuenta"),
            Reply("Debes ochenta y cuatro dólares.", "next"),
        ],
        pack_id="utilities",
        leaf=("account", "billing_question"),
        caller="caller_l310",
    )
    await call.say("me llegó la factura de la luz muy alta")
    await call.hears("Marca tu PIN.")
    await call.press("2468#")
    await call.hears("Debes ochenta")
    assert call.case.fields["account_number"].value == "L310"
    assert call.brain.inputs[3].manual_step == "read_account"
    assert call.case.task_status == "verified_done"


@pytest.mark.parametrize("ordered", [False, True])
async def test_the_shared_location_goes_into_the_case(start: Start, ordered: bool) -> None:
    script = Script(location_seconds=0.6 if ordered else 0.05, place="salida 12")
    told = {
        "in_traffic": False,
        "location": "la I-95",
        "vehicle": "un sedán gris",
        "spare_tire": True,
    }
    call = await start(
        [
            Reply("Marca tu PIN.", "verify"),
            Reply("Te paso con Elena.", "handoff", handoff="dispatch"),
            Reply("Te mando un enlace.", "locate", action="pedir_ubicacion"),
            *(
                [
                    Reply("I-95, sedán gris, con repuesto. ¿Sí?", "confirm_order", fields=told),
                    Reply("Creo la orden.", "create_order", action="crear_orden"),
                    Reply("Ya está creada.", "call_technician"),
                ]
                if ordered
                else []
            ),
            Reply("Ya te ubiqué.", "complete_fields"),
        ],
        script=script,
        pack_id="roadside",
        leaf=("tires", "flat_tire"),
        caller="caller_r204",
    )
    await call.say("se me ponchó una llanta y no estoy en el tráfico")
    await call.hears("Marca tu PIN.")
    await call.press("2468#")
    await call.hears("Te mando un enlace.")
    if ordered:
        await call.say("estoy en la I-95, no hay tráfico cerca")
        await call.hears("¿Sí?")
        await call.say("sí, está bien")
    await call.hears("Ya te ubiqué.")
    assert call.case.fields["membership"].value == "R204"
    location = call.case.fields["location"]
    assert (location.value, location.source) == (
        ("la I-95", "caller") if ordered else ("salida 12", "tool")
    )


async def test_a_move_outside_the_table_does_not_ask_for_a_pin(start: Start) -> None:
    call = await start(
        [Reply("Te paso con Marco.", "handoff", handoff="dispatch")],
        pack_id="municipal",
        leaf=("streets", "pothole"),
    )
    await call.say("hay un bache enorme en Harbor Road 9")
    await call.hears(phrase("repeat", "es"))
    assert call.case.active_specialist == "reception"
    assert not any("PIN" in said for said in call.line.said)


# Reconexión


async def test_after_a_drop_the_order_is_not_created_again(start: Start) -> None:
    first = await start(ORDER[:4])
    await reach_dispatch(first)
    await first.until(lambda: first.orders() == 1)
    again = Reply("La creo.", "call_technician", action="crear_orden")
    call = await start([again, Reply("Ya está creada.", "close")], before=first)
    await call.say("¿y la orden?")
    await call.hears("Ya está creada.")
    assert call.orders() == 1
    assert call.case.verified
    assert "asistente virtual" not in " ".join(call.line.said)
    assert call.line.voices  # Vuelve con la voz de quien hablaba.


async def test_a_yes_after_the_drop_answers_the_question_before_it(start: Start) -> None:
    first = await start(ORDER[:3])
    await first.say(PROBLEM)
    await first.hears("Marca tu PIN.")
    await first.press("2468#")
    await first.hears("¿Está bien?")
    await first.until(lambda: first.case.fields.get("leak_source"))
    call = await start(ORDER[3:4], before=first)
    await call.hears("se cortó un momento")
    await call.say("sí, está bien")
    await call.until(lambda: call.orders() == 1)


async def test_the_protocol_goes_on_after_a_drop(start: Start) -> None:
    first = await start(script=Script(human="no_answer"))
    await first.say("huele a gas en la cocina")
    await first.until(lambda: first.line.fixed)
    call = await start(before=first)
    await call.until(lambda: call.line.fixed)
    assert call.line.fixed[0] == SAY["gas_smell"]["es"]


async def test_a_danger_question_is_still_open_after_a_drop(start: Start) -> None:
    first = await start()
    first.understanding.danger = {"raro": "gas_smell"}
    await first.say("hay algo raro en toda la casa")
    await first.hears(phrase("danger_check", "es"))
    call = await start(before=first)
    await call.say("sí")
    await call.until(lambda: call.case.safety_flag)


async def test_what_is_saved_has_no_pin(start: Start) -> None:
    call = await start([Reply("Marca tu PIN.", "verify"), Reply("En el teclado.", "verify")])
    await call.say(PROBLEM)
    await call.hears("Marca tu PIN.")
    await call.say("mi pin es dos cuatro seis ocho")
    await call.hears("En el teclado.")
    await call.director.close()
    saved = await call.store.get(call.case.case_id)
    assert saved
    assert "seis" not in saved.model_dump_json()
    assert saved.case.task_status == "open"  # Si vuelve, no aparece como abandonada.


async def test_a_broken_store_does_not_stop_the_call(
    start: Start, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(self: LocalStore, state: object) -> None:
        raise ConnectionError

    monkeypatch.setattr(LocalStore, "put", broken)
    call = await start([Reply("Cuéntame más.", "understand")])
    await call.say(PROBLEM)
    await call.hears("Cuéntame más.")


# Topes


async def test_at_the_time_limit_a_person_takes_the_call(start: Start) -> None:
    call = await start(settings=replace(FAST, max_seconds=0.05))
    await call.until(lambda: call.line.handoff)
    assert phrase("time_limit", "es") in call.line.said
    assert call.case.task_status == "handed_to_human"
    assert ("runtime", "call_limit") in {(e.layer, e.kind) for e in call.events}


async def test_at_the_limit_with_nobody_there_the_session_still_ends(start: Start) -> None:
    script = Script(human="no_answer")
    call = await start(settings=replace(FAST, max_seconds=0.05), script=script)
    await call.until(lambda: call.line.handoff)
    assert call.line.said[-1] == phrase("call_later", "es")
    assert call.line.handoff and call.line.handoff["reason"] == "time_limit"


async def test_the_limit_never_cuts_an_emergency(start: Start) -> None:
    script = Script(human="no_answer")
    call = await start(settings=replace(FAST, max_seconds=0.3), script=script)
    await call.say("huele a gas en la cocina")
    await asyncio.sleep(0.5)
    assert call.line.handoff is None
    assert not call.director.over


async def test_a_finished_case_says_goodbye_at_the_limit(start: Start) -> None:
    done = [Reply("Aceptó.", "notify", action="enviar_sms"), Reply("Listo.", "close")]
    call = await start([*ORDER, *done], settings=replace(FAST, max_seconds=2))
    await reach_dispatch(call)
    await call.until(lambda: call.case.task_status == "verified_done")
    await call.until(lambda: call.line.handoff is not None)
    assert call.line.handoff == {}
    assert call.line.said[-1] == phrase("goodbye", "es")


async def test_a_denied_action_is_corrected_only_once(start: Start) -> None:
    order = Reply("Creo la orden.", "create_order", action="crear_orden")
    call = await start([*ORDER[:2], *[order] * 5])
    await call.say(PROBLEM)
    await call.hears("Marca tu PIN.")
    await call.press("2468#")
    await call.hears(phrase("repeat", "es"))
    assert call.line.said.count("Creo la orden.") == 2


# Voz a pedido y memoria


async def test_slower_lasts_for_the_whole_call(start: Start) -> None:
    call = await start(ORDER[:3])
    await call.say("¿puede hablar más despacio?")
    await call.hears("te hablo más despacio")
    assert "¿Qué está pasando?" in call.line.said[-1]  # Repite lo que no se entendió.
    assert not call.brain.inputs
    await call.say(PROBLEM)
    await call.hears("Marca tu PIN.")
    await call.press("2468#")
    await call.hears("¿Está bien?")
    assert call.line.paces == ["slow", "slow"]  # También con Marco.


async def test_the_caller_can_ask_for_another_voice(start: Start) -> None:
    call = await start()
    await call.say("¿me puede atender otra voz?")
    await call.hears(phrase("other_voice", "es"))
    assert call.line.voices[0] != "v"
    assert call.case.voice.reason == "La pidió quien llama"


@pytest.mark.parametrize(
    ("said", "kind"),
    [
        ("Más despacio, por favor", "slower"),
        ("hablas muy rápido", "slower"),
        ("Could you speak more slowly?", "slower"),
        ("I'm hard of hearing", "slower"),
        ("can I get a different voice", "other_voice"),
        ("el agua baja más lento que ayer", None),
        ("the leak won't slow down", None),
        ("vengan rápido por favor", None),
    ],
)
def test_requests_about_the_voice(said: str, kind: str | None) -> None:
    found = voice_request(said)
    assert (found.kind if found else None) == kind


async def test_past_calls_wait_for_the_pin(start: Start) -> None:
    case = PastCase(
        case_id=uuid4(), leaf="ceiling_leak", task_status="open", order_numbers=["A-1007"],
        closed_at=datetime.now(UTC),
    )  # fmt: skip
    past = Remembered(language="en", pace="slow", cases=[case])
    call = await start(ORDER[:3], past=past)
    assert "virtual assistant" in call.line.said[0]
    assert call.line.paces == ["slow"]
    await call.say(PROBLEM, "en")
    await call.hears("Marca tu PIN.")
    assert "A-1007" not in call.brain.inputs[0].summary
    await call.press("2468#")
    await call.hears("¿Está bien?")
    assert "A-1007" in call.brain.inputs[-1].summary


async def test_old_turns_stay_in_the_summary(start: Start) -> None:
    call = await start([Reply(f"Dime {i}.", "understand") for i in range(6)])
    for i in range(6):
        await call.say("la gotera es azul" if i == 0 else f"dato {i}")
        await call.hears(f"Dime {i}.")
        await call.until(lambda: call.director._speaking is None)
    assert "gotera es azul" in call.brain.inputs[-1].summary
