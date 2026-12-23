"""El director con la puerta y los servidores simulados de verdad; solo el modelo es de guion."""

import asyncio
import json
from collections.abc import AsyncGenerator, AsyncIterator, Callable, Sequence
from contextlib import AsyncExitStack
from typing import Any
from uuid import uuid4

import pytest

from koro.contracts import Branch, CaseFile, KoroEvent, TurnInput, TurnOutput
from koro.contracts.case import CallerRef, VoiceChoice
from koro.contracts.common import Language
from koro.director import Director, Settings
from koro.director.phrases import PHRASES, clearly_no, phrase
from koro.mcp_mocks import Script, World, connect, load_seed
from koro.packs import PACKS_DIR, load_pack
from koro.relay_sim import Reply, ScriptedBrain
from koro.specialists import Failed, Sentence, TurnEvent
from koro.tools import MemoryLedger
from koro.understanding import Reading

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
PROBLEM = "me está entrando agua por el techo"
FAST = Settings(pin_pause=0.05, hold_after=60, chars_per_second=1e6, check_every=0.02)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


class FakeLine:
    def __init__(self) -> None:
        self.said: list[str] = []
        self.voices: list[str] = []
        self.handoff: dict[str, str] | None = None
        self.fixed: list[str] = []
        """Lo que no se puede interrumpir."""

    async def say(self, text: str, *, last: bool, interruptible: bool = True) -> None:
        if text.strip():
            self.said.append(text.strip())
        if not interruptible:
            self.fixed.append(text.strip())

    async def speak_as(self, language: Language, voice_id: str) -> None:
        self.voices.append(voice_id)

    async def end(self, handoff: dict[str, str]) -> None:
        self.handoff = handoff


class FakeUnderstanding:
    """Ubica por una palabra; lo demás no encaja en nada."""

    def __init__(self) -> None:
        self.danger: dict[str, str] = {}

    def read(self, text: str) -> Reading:
        if any(word in text for word in self.danger):
            return Reading(None, None, 0.9)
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
        ) -> Call:
            quick = {"technician_seconds": 0.05, "sms_seconds": 0.02, "human_seconds": 0.05}
            world = World(load_seed(BUILDINGS), (script or Script()).model_copy(update=quick))
            servers = await stack.enter_async_context(connect(world))
            line = FakeLine()
            case = CaseFile(
                case_id=uuid4(),
                pack_id="buildings",
                pack_version="0.1.0",
                caller=CallerRef(caller_id=caller),
                language="es",
                voice=VoiceChoice(voice_id="v", reason="prueba"),
            )
            understanding = FakeUnderstanding()
            events: list[KoroEvent] = []
            brain = brain or ScriptedBrain(replies)
            director = Director(
                PACK, BUILDINGS, case, line, brain, understanding, servers, MemoryLedger(),
                settings=settings, emit=events.append,
            )  # fmt: skip
            call = Call(director, line, brain, world)
            call.understanding, call.events = understanding, events
            running = asyncio.create_task(director.run())

            async def stop() -> None:
                running.cancel()
                await asyncio.gather(running, return_exceptions=True)
                await director.close()

            stack.push_async_callback(stop)
            await director.start()
            return call

        yield make


ORDER = [
    Reply("Marca tu PIN.", "verify"),
    Reply("Te paso con Marco.", "handoff", handoff="dispatch"),
    Reply("Creo la orden.", "create_order", action="crear_orden", fields=LEAK, confirmed=True),
    Reply("Llamo al técnico.", "call_technician", action="llamar_tecnico"),
]


async def reach_dispatch(call: Call) -> None:
    await call.say(PROBLEM)
    await call.hears("Marca tu PIN.")
    await call.press("2468#")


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
    call = await start([*ORDER[:3], again, Reply("Ya está.", "close")])
    await reach_dispatch(call)
    await call.hears("Ya está.")
    assert call.orders() == 1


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


class SlowBrain:
    """Dice una frase y se queda pensando hasta que lo cortan. La segunda vez termina."""

    def __init__(self) -> None:
        self.inputs: list[TurnInput] = []

    async def turn(self, turn: TurnInput) -> AsyncGenerator[TurnEvent]:
        self.inputs.append(turn)
        yield Sentence("Primera frase." if len(self.inputs) == 1 else "Segunda respuesta.")
        await asyncio.sleep(60)


async def test_talking_over_koro_keeps_only_what_sounded(start: Start) -> None:
    call = await start(brain=SlowBrain())
    await call.say(PROBLEM)
    await call.hears("Primera frase.")
    await call.director.interrupted("Primera")
    await call.say("espera, es otra cosa")
    await call.hears("Segunda respuesta.")
    turns = call.brain.inputs[-1].recent_turns
    assert (turns[-2].text, turns[-2].interrupted) == ("Primera", True)
    assert turns[-1].text == "espera, es otra cosa"


class BrokenBrain:
    async def turn(self, turn: TurnInput) -> AsyncGenerator[TurnEvent]:
        yield Failed("timeout")


class CrashingBrain:
    async def turn(self, turn: TurnInput) -> AsyncGenerator[TurnEvent]:
        raise RuntimeError
        yield


@pytest.mark.parametrize("brain", [BrokenBrain(), CrashingBrain()])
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


def test_phrases_cover_every_pack_language() -> None:
    for folder in PACKS_DIR.glob("*/pack.yaml"):
        for language in load_pack(folder.parent).manifest.languages:
            assert all(language in options for options in PHRASES.values())


@pytest.mark.parametrize(
    ("said", "expected"),
    [("No.", True), ("no, todo bien", True), ("Nope", True), ("no sé", False),
     ("No, I'm not sure", False), ("sí", False), ("nosotros creemos que sí", False)],
)  # fmt: skip
def test_clear_no(said: str, expected: bool) -> None:
    assert clearly_no(said) is expected
