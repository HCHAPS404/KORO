"""Decide quién habla y qué se ejecuta. El modelo propone; aquí se aprueba."""

import asyncio
import logging
from collections.abc import AsyncGenerator, Callable, Mapping, Sequence
from contextlib import aclosing
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, Protocol
from uuid import UUID, uuid4

from pydantic import JsonValue

from koro.agreement import ORDERS, WRITES, agreed, unconfirmed
from koro.contracts import (
    Branch,
    CaseFile,
    FieldValue,
    Handoff,
    KoroEvent,
    Pack,
    SafetyFlag,
    ToolOutcome,
    ToolRequest,
    ToolResult,
    TurnInput,
    TurnOutput,
    Utterance,
    VoiceChoice,
    idempotency_key,
)
from koro.contracts.common import HandoffTarget, Language, Layer, Pace, Role, Urgency
from koro.contracts.turn import MAX_RECENT_TURNS
from koro.guard import Blocked, GuardedEvent, mask
from koro.memory import CallState, CallStore, Remembered, merge
from koro.memory.call import _line, _shorten
from koro.packs import field_dangers, safety_triggers
from koro.specialists import Failed, Finished, Header, Sentence, Waiting
from koro.specialists.engine import Tier
from koro.tools import Ledger, ToolGate
from koro.tools.catalog import Server, asks_pin, checks_pin
from koro.tools.gate import Connection
from koro.understanding import NONE, Heard, Reading, next_branch
from koro.voice import another_voice, choose_voice, voice_request

from .manual import read_manuals
from .phrases import clearly_no, filler, phrase

log = logging.getLogger(__name__)

MIN_WORDS_FIRST = 2
"""Lo primero que dice la persona: “Hola, buenas” ya muestra en qué idioma habla."""
MIN_WORDS = 3
"""Con menos palabras (“sí”, “4B”) no se cambia de idioma."""
MIN_WORDS_TO_PLACE = 5
"""Una respuesta corta (“sí, está bien”) no describe un problema: no se clasifica."""
MAX_CHAIN = 6
"""Turnos seguidos sin que hable quien llama."""
PIN_LENGTH = range(4, 9)
SAVE_SECONDS = 2.0
"""Si Redis no contesta, la llamada sigue sin guardar."""


class Line(Protocol):
    """La llamada, vista desde el director. Con la línea cerrada no hace nada."""

    async def say(self, text: str, *, last: bool, interruptible: bool = True) -> None: ...

    async def speak_as(self, language: Language, voice_id: str, pace: Pace) -> None: ...

    async def end(self, handoff: dict[str, str]) -> None:
        """Vacío: colgar. Con datos: que siga una persona."""
        ...


class Brain(Protocol):
    """Uno por llamada. Lo que dice ya pasó por la guardia."""

    def prepare(self, turn: TurnInput) -> None:
        """Quien llama sigue hablando: puede empezar a pensar, sin que nada suene."""
        ...

    async def cancel(self) -> None:
        """Lo que se preparó ya no sirve."""
        ...

    def turn(self, turn: TurnInput) -> AsyncGenerator[GuardedEvent]: ...


class Understanding(Protocol):
    """Lo que el director usa de `Classifier`."""

    def read(self, text: str) -> Reading: ...

    def probabilities(self, texts: Sequence[str]) -> list[dict[str, float]]: ...


@dataclass(frozen=True)
class Settings:
    tiers: Mapping[Role, Tier] = field(default_factory=dict)
    """Qué nivel de modelo usa cada especialista. Quien no esté usa `fast`."""
    danger: float = 0.5
    """Desde esta probabilidad se hace la pregunta de seguridad. No activa sola el protocolo."""
    pin_pause: float = 2.0
    """Sin `#`, el PIN se da por terminado tras esta pausa."""
    hold_after: float = 10.0
    """Silencio máximo mientras algo sigue en curso."""
    chars_per_second: float = 14.0
    """Para calcular cuándo termina de sonar una frase: Twilio no lo avisa por omisión."""
    filler_again: float = 1.0
    """Lo que se atrasa la frase de espera si en el turno anterior ya sonó una."""
    max_seconds: float = 360.0
    """Lo que dura una llamada. En peligro no se corta."""
    check_every: float = 1.0
    """Cada cuánto se pregunta por una operación pendiente."""


class Director:
    """Los avisos (`heard`, `digit`, `interrupted`) cambian el estado y despiertan a `run`,
    que es el único que habla con el modelo. Un efecto en curso nunca se cancela.
    """

    def __init__(
        self,
        pack: Pack,
        folder: Path,
        case: CaseFile,
        line: Line,
        brain: Brain,
        understanding: Understanding,
        servers: Mapping[Server, Connection],
        ledger: Ledger,
        *,
        store: CallStore | None = None,
        settings: Settings = Settings(),
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        emit: Callable[[KoroEvent], None] | None = None,
    ) -> None:
        self.case = case
        self.step = "greet"
        self.turns: list[Utterance] = []
        self.over = False
        self.history = ""
        """De llamadas anteriores. El modelo solo la ve tras el PIN."""
        self._pack, self._line, self._brain = pack, line, brain
        self._understanding, self._settings, self._now = understanding, settings, now
        self._emit, self._store = emit, store
        self._changed = asyncio.Event()
        self._gate = ToolGate(pack, servers, ledger, now=now, emit=self._tool_event)
        self._manuals = read_manuals(pack, folder)
        self._tools = {item.role: list(item.tools) for item in pack.manifest.specialists}
        self._moves = {(move.from_role, move.to) for move in pack.transitions}
        self._leaves = {
            leaf.id: (category.id, leaf) for category in pack.tree for leaf in category.leaves
        }

        self._results: dict[str, ToolOutcome] = {}
        self._wake = asyncio.Event()
        self._speaking: asyncio.Task[TurnOutput | Heard | Failed | None] | None = None
        self._background: set[asyncio.Task[None]] = set()
        self._pending = 0
        self._exit: Literal["safety", "human"] | None = None
        self._transfers = 0
        self._danger: str | None = None
        self._cleared: set[str] = set()
        self._time_up = False
        self._pin = ""
        self._pin_timer: asyncio.Task[None] | None = None
        self._failures = 0
        self._denied = False
        """La puerta ya negó algo desde que habló la persona."""
        self._turn = 0
        self._fillers = 0
        self._filler_turn = -1
        self._asked_with: list[Utterance] = []
        """Lo que se había dicho cuando empezó el último turno del modelo."""
        self._heard_at: float | None = None
        self._quiet_at = 0.0

    # Avisos de la línea

    async def start(self, past: Remembered | None = None) -> None:
        """Saluda sin pasar por el modelo y, mientras suena, busca el número."""
        self._spawn(self._watch_time())
        if past:
            await self._recognize(past)
        greeting = self._manuals["reception"].lines["greet"][self.case.language]
        self.step = "understand"
        if "buscar_cliente" in self._tools["reception"]:
            self._spawn(self._lookup())
        await self._say(greeting)

    async def resume(self, state: CallState) -> None:
        """La conexión se cayó y volvió, quizá en otro servidor: sigue donde estaba."""
        self.case, self.step, self.turns = state.case, state.step, [*state.turns]
        self.history = state.history
        self._spawn(self._watch_time())
        self._turn = sum(item.speaker == "koro" for item in self.turns)
        outcomes = await self._gate.outcomes(self.case.case_id)
        self._results = {item.tool: item for item in outcomes}
        self._transfers = sum(item.tool == "traspasar_humano" for item in outcomes)
        await self._sync_actions()
        self._event("director", "call_resumed")
        await self._speak_as_chosen()
        if self.case.active_specialist == "safety":
            self._exit = "safety"
            await self._say_approved()
            self._wake.set()
            return

        waiting = [
            (item.tool, item.result.operation_id)
            for item in outcomes
            if item.result.status == "pending" and item.tool != "traspasar_humano"
        ]
        for tool, operation_id in waiting:
            if operation_id:
                self._spawn(self._follow(tool, operation_id))
        if "buscar_cliente" in self._tools["reception"] and "buscar_cliente" not in self._results:
            self._spawn(self._lookup())

        last = self.turns[-1] if self.turns else None
        asked = last.text if last and last.speaker == "koro" and "?" in last.text else ""
        if asked == phrase("danger_check", self.case.language):
            self._danger = self._likely_danger()
        # No se recuerda: el “sí” que venga contesta la pregunta de antes.
        await self._sound(f"{phrase('back', self.case.language)} {asked}".strip(), last=True)
        if not asked and not waiting:
            self._wake.set()

    async def heard(self, said: str, language: str, *, final: bool) -> None:
        said = said.strip()
        if self.over or not said:
            return
        self._quiet_at = max(self._quiet_at, _clock())
        if self._exit != "safety" and (found := self._trigger(said, language)):
            trigger, spoken = found
            # Antes de la frase aprobada: tiene que sonar en el idioma de quien llama.
            await self._switch_language(spoken)
            await self._protect(trigger, source="phrase")
            if final:
                self._remember("caller", said)
            return
        if not final:
            self._think_ahead(said, language)
            return

        self._heard_at = _clock()
        await self._stop_speaking()
        if self._exit != "safety" and (new := self._new_language(said, language)):
            await self._switch_language(new)
        self._remember("caller", said)
        if self._exit is None and await self._voice_asked(said):
            await self._brain.cancel()
            return
        if self._exit is None and await self._understood(said):
            await self._brain.cancel()
            return
        self._wake.set()

    async def digit(self, digit: str) -> None:
        """El PIN solo llega por teclado: no pasa por el modelo ni por los registros."""
        if self.over or self._exit or self.case.verified:
            return
        if not checks_pin(self._pack, self.case.active_specialist):
            return  # Hay sectores donde reportar no pide PIN.
        if self._pin_timer:
            self._pin_timer.cancel()
        if digit == "*":
            self._pin = ""
        elif digit == "#":
            await self._submit_pin()
        elif digit.isdigit():
            self._pin += digit
            self._pin_timer = self._spawn(self._pin_paused())

    async def interrupted(self, sounded: str) -> None:
        """Quien llama habló encima: se recuerda solo lo que alcanzó a sonar."""
        if self._exit == "safety":
            return
        await self._stop_speaking()
        self._quiet_at = _clock()
        for index in range(len(self.turns) - 1, -1, -1):
            if self.turns[index].speaker == "koro":
                update = {"text": sounded or self.turns[index].text, "interrupted": True}
                self.turns[index] = self.turns[index].model_copy(update=update)
                break

    async def close(self) -> None:
        """La línea se cortó. Lo que ya se pidió a la puerta queda registrado allí, y lo demás
        se guarda como estaba, por si la llamada vuelve.
        """
        await self._save()
        if self.case.task_status == "open":
            self._write("director", task_status="abandoned")
        self.over = True
        await self._brain.cancel()
        self._event("director", "call_ended", status=self.case.task_status)
        tasks = [*self._background]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    @property
    def numbers(self) -> list[str]:
        """Las órdenes y los reportes que creó esta llamada."""
        found = []
        for tool in (*ORDERS, "reservar_visita"):
            done = self._results.get(tool)
            if done and done.result.verified:
                data = done.result.data
                found += [
                    str(data[name]) for name in ("order_number", "report_number") if data.get(name)
                ]
        return found

    async def run(self) -> None:
        """El hilo de la conversación. Corre hasta que se cancela o termina la llamada."""
        self._spawn(self._keep_company())
        self._spawn(self._keep_saved())
        while not self.over:
            await self._wake.wait()
            self._wake.clear()
            try:
                if self._exit:
                    await self._transfer()
                else:
                    await self._talk()
            except Exception as error:
                # Un error nuestro no puede dejar la línea muda. Solo el tipo: puede traer datos.
                log.error("el turno falló: %s", type(error).__name__)
                await self._failed()

    # Conversación

    async def _talk(self) -> None:
        self._denied = False
        for _ in range(MAX_CHAIN):
            if self._exit or self.over:
                return
            self._wake.clear()
            self._turn += 1
            self._speaking = asyncio.create_task(self._speak())
            try:
                output = await self._speaking
            except asyncio.CancelledError:
                task = asyncio.current_task()
                if task and task.cancelling():
                    self._speaking.cancel()
                    raise
                return  # Hablaron encima. Si dijeron algo, `heard` ya despertó a `run`.
            finally:
                self._speaking = None
            if isinstance(output, Failed):
                await self._failed()
                return
            if isinstance(output, Heard):
                assert output.danger
                await self._protect(output.danger, source="second_reading")
                return
            if output is None:  # Traspaso negado: ya se pidió el PIN.
                return
            self._failures = 0
            if not await self._apply(output):
                return
        log.warning("cadena de turnos sin respuesta de quien llama")

    async def _speak(self) -> TurnOutput | Heard | Failed | None:
        """Un turno del modelo, sonando frase por frase."""
        role = self.case.active_specialist
        turn = self._turn_input(self.case, self.turns)
        self._asked_with = turn.recent_turns
        spoken: list[str] = []
        finished = emergency = False
        waiting: asyncio.Task[None] | None = None
        try:
            async with aclosing(self._brain.turn(turn)) as events:
                async for event in events:
                    match event:
                        case Waiting():
                            waiting = waiting or self._spawn(self._fill())
                        case Header(handoff_request=to) if to and not self._approved(to):
                            return await self._refuse(to)
                        case Header(handoff_request=to):
                            emergency = to == "safety"
                        case Heard(danger=danger):
                            if danger:
                                return event
                            self._relocate(event)
                        case Blocked(reasons=reasons, model=model):
                            # Sin el texto: puede traer datos personales.
                            self._event(
                                "guard", "blocked", role=role, model=model, reasons=[*reasons]
                            )
                        case Sentence() if emergency:
                            pass  # Habla el protocolo, con la frase aprobada.
                        case Sentence(text=text):
                            if waiting:
                                waiting.cancel()
                            spoken.append(text)
                            await self._sound(text)
                        case Finished():
                            finished = True
                            self._event(
                                "specialist",
                                "turn_finished",
                                event.total_ms,
                                role=role,
                                model=event.model,
                                first_token_ms=event.first_token_ms,
                            )
                            return event.output
                        case Failed():
                            self._event("specialist", "turn_failed", role=role, reason=event.reason)
                            return event
            return Failed("no_end")
        finally:
            if waiting:
                waiting.cancel()
            if spoken:
                self._remember("koro", " ".join(spoken), interrupted=not finished)
                await self._line.say("", last=True)

    def _turn_input(self, case: CaseFile, turns: list[Utterance]) -> TurnInput:
        role = case.active_specialist
        return TurnInput(
            specialist=role,
            case=case,
            manual_step=self.step,
            recent_turns=turns[-MAX_RECENT_TURNS:],
            summary=self._summary(turns),
            tool_results=list(self._results.values()),
            allowed_tools=self._tools[role],
            model_tier=self._settings.tiers.get(role, "fast"),
        )

    def _summary(self, turns: list[Utterance]) -> str:
        """Lo que ya no cabe en los últimos turnos y, tras el PIN, las llamadas anteriores."""
        older = _shorten([_line(item) for item in turns[:-MAX_RECENT_TURNS]])
        history = self.history if self.case.verified else ""
        return "\n".join(part for part in (history, older) if part)

    def _think_ahead(self, said: str, language: str) -> None:
        """Adelanta el turno como si la frase ya hubiera terminado. No cambia el expediente."""
        if self._exit or self._speaking or self._danger:
            return
        case = self.case
        if new := self._new_language(said, language):
            case = case.updated_by("perception", language=new)
        if len(said.split()) >= MIN_WORDS_TO_PLACE:
            branch, urgency, danger = self._place(said)
            if danger:
                return  # Al terminar la frase, el director hará la pregunta de seguridad.
            if branch:
                case = case.updated_by("understanding", branch=branch, urgency=urgency)
        heard = Utterance(speaker="caller", text=self._masked(said), language=case.language)
        self._brain.prepare(self._turn_input(case, [*self.turns, heard]))

    async def _apply(self, output: TurnOutput) -> bool:
        """Guarda, ejecuta y traspasa. Verdadero si KORO debe seguir hablando."""
        self._take_fields(output)
        self.step = output.next_step
        self._changed.set()

        if output.handoff_request == "safety":
            await self._protect(self._likely_danger(), source="specialist")
            return False
        if dangers := field_dangers(self._pack, self.case):
            await self._protect(dangers[0], source="field")
            return False
        result: ToolResult | None = None
        if output.action:
            args: dict[str, JsonValue] = {arg.name: arg.value for arg in output.action.args}
            role = self.case.active_specialist
            result = await self._execute(output.action.tool, args, role)
        # Mientras la herramienta corría pudo activarse el protocolo: ese manda.
        if self._exit:
            return False
        if output.handoff_request == "human":
            self._leave_to_human()
            return False
        if output.handoff_request:
            await self._move(output.handoff_request)
            return True
        if result and result.status == "denied":
            if self._denied:  # Ya se corrigió una vez: insistir no lo arregla.
                await self._failed()
                return False
            self._denied = True
        return result is not None and result.status != "pending"

    def _take_fields(self, output: TurnOutput) -> None:
        """Qué dato quedó confirmado lo decide lo que la persona contestó, no el modelo."""
        heard = self._asked_with
        fields = merge(self._pack, self.case, output.fields_filled, heard)
        if output.action and output.action.tool in WRITES and agreed(self._pack, self.case, heard):
            # El sí fue a lo que ya estaba anotado; un valor nuevo sigue sin confirmar.
            for name in unconfirmed(self._pack, self.case):
                if fields[name].value == self.case.fields[name].value:
                    fields[name] = fields[name].model_copy(update={"confirmed": True})
        if fields != self.case.fields:
            self._write("specialist", fields=fields)

    async def _failed(self) -> None:
        self._failures += 1
        if self._exit or self.over:
            return
        if self._failures >= 2:
            await self._say(phrase("to_human", self.case.language))
            self._leave_to_human()
        else:
            await self._say(phrase("repeat", self.case.language))

    # Traspasos

    def _approved(self, to: HandoffTarget) -> bool:
        """Seguridad y una persona, siempre. A otro especialista, con el PIN si hace falta."""
        if (self.case.active_specialist, to) not in self._moves:
            return False
        return to in ("safety", "human") or not self._waits_pin()

    def _waits_pin(self) -> bool:
        """El caso pide PIN y a quien habla le toca verificarlo. Si no le toca, lo hará quien
        sigue; la puerta igual lo exige antes de actuar o de leer una cuenta.
        """
        role = self.case.active_specialist
        return (
            not self.case.verified
            and asks_pin(self._pack, self.case)
            and checks_pin(self._pack, role)
        )

    async def _refuse(self, to: HandoffTarget) -> Failed | None:
        if not self._waits_pin():
            self._record_handoff(to, approved=False, reason="not_in_table")
            return Failed("bad_handoff")
        self._record_handoff(to, approved=False, reason="pin_required")
        if "verify" in self._manuals[self.case.active_specialist].steps:
            self.step = "verify"
        await self._say(phrase("ask_pin", self.case.language))
        return None

    async def _move(self, to: Literal["dispatch", "agenda", "registry"]) -> None:
        self._record_handoff(to, approved=True, reason=self.step)
        self._write("director", active_specialist=to)
        self.step = self._manuals[to].steps[0]
        await self._use_voice()

    def _record_handoff(self, to: HandoffTarget, *, approved: bool, reason: str) -> None:
        role = self.case.active_specialist
        move = Handoff(from_role=role, to=to, approved=approved, reason=reason, at=self._now())
        self._write("director", handoffs=[*self.case.handoffs, move])
        self._event("director", "handoff", from_role=role, to=to, approved=approved, reason=reason)

    def _leave_to_human(self) -> None:
        self._record_handoff("human", approved=True, reason="requested")
        self._exit = "human"
        self._wake.set()

    async def _transfer(self) -> None:
        """Busca a una persona. Nunca cuelga: si nadie contesta, KORO sigue en la línea."""
        mode = self._exit
        self._transfers += 1
        result = await self._execute(
            "traspasar_humano", {}, "safety", item=str(self._transfers), watch=False
        )
        if result.status == "pending" and result.operation_id:
            self._pending += 1
            try:
                done = await self._gate.wait(
                    self.case.case_id, result.operation_id, self._settings.check_every
                )
            finally:
                self._pending -= 1
            result = done.result
            await self._sync_actions()
        if self._exit != mode:  # Pidió una persona y en la espera apareció un peligro.
            self._wake.set()
        elif result.verified:
            self._write("director", task_status="handed_to_human")
            flag = self.case.safety_flag
            await self._hang_up(
                {
                    "case_id": str(self.case.case_id),
                    "reason": flag.trigger_id if flag else "requested",
                    "language": self.case.language,
                }
            )
        elif mode == "safety":
            await self._say_approved()
        elif self._time_up:
            await self._say(phrase("call_later", self.case.language))
            await self._hang_up({"case_id": str(self.case.case_id), "reason": "time_limit"})
        else:
            self._exit = None
            self._failures = 0
            await self._say(phrase("no_human", self.case.language))

    async def _hang_up(self, handoff: dict[str, str]) -> None:
        """Deja terminar lo que suena y cierra la sesión."""
        await asyncio.sleep(max(0.0, self._quiet_at - _clock()))
        self.over = True
        await self._line.end(handoff)

    async def _watch_time(self) -> None:
        """Al llegar al tope, sigue una persona. Cuenta desde que entró la llamada, aunque se
        haya reconectado.
        """
        began = self.case.contacts[0].started_at if self.case.contacts else self._now()
        gone = (self._now() - began).total_seconds()
        await asyncio.sleep(max(0.0, self._settings.max_seconds - gone))
        if self.over or self._exit == "safety":
            return
        self._time_up = True
        self._event("runtime", "call_limit", limit="duration")
        if self._exit:  # Ya la está pasando a una persona.
            return
        await self._brain.cancel()
        await self._stop_speaking()
        if self.case.task_status == "verified_done":
            await self._say(phrase("goodbye", self.case.language))
            await self._hang_up({})
            self._wake.set()
            return
        await self._say(phrase("time_limit", self.case.language))
        self._leave_to_human()

    # Seguridad

    def _trigger(self, said: str, heard_as: str) -> tuple[str, Language] | None:
        """El peligro y el idioma en que se nombró. Mira todos los idiomas del paquete:
        el que detecta Twilio puede estar mal, sobre todo en una frase a medias.
        """
        languages = [*self._pack.manifest.languages]
        languages.sort(key=lambda item: (item != heard_as, item != self.case.language))
        for language in languages:
            if triggers := safety_triggers(self._pack, language, said):
                return triggers[0], language
        return None

    async def _protect(self, trigger: str, *, source: str) -> None:
        """Protocolo fijo: calla lo que suene, dice la frase aprobada y busca a una persona."""
        self._exit = "safety"
        self._danger = None
        await self._brain.cancel()
        await self._stop_speaking()
        self._write("safety", safety_flag=SafetyFlag(trigger_id=trigger, detected_at=self._now()))
        self._event("safety", "protocol", trigger=trigger, source=source)
        self._record_handoff("safety", approved=True, reason=trigger)
        role = self.case.active_specialist
        self._write("director", active_specialist="safety")
        # Conserva la voz que está hablando.
        voice = choose_voice(self._pack, role, self.case.language, "distress")
        self._write("voice", voice=voice)
        await self._say_approved()
        self._wake.set()

    async def _say_approved(self) -> None:
        flag = self.case.safety_flag
        assert flag
        trigger = next(item for item in self._pack.safety if item.id == flag.trigger_id)
        await self._say(trigger.say[self.case.language], interruptible=False)

    def _likely_danger(self) -> str:
        """El especialista vio un peligro que ninguna frase nombró: cuál es el más probable."""
        said = " ".join(t.text for t in self.turns[-MAX_RECENT_TURNS:] if t.speaker == "caller")
        chances = self._understanding.probabilities([said])[0]
        return max((item.id for item in self._pack.safety), key=lambda i: chances.get(i, 0.0))

    # Comprensión

    async def _understood(self, said: str) -> bool:
        """Ubica la llamada. Verdadero si el director ya respondió y no hace falta el modelo."""
        if leaf := self._danger:
            self._danger = None
            if not clearly_no(said):
                await self._protect(leaf, source="danger_check")
                return True
            self._cleared.add(leaf)
            return False
        if len(said.split()) < MIN_WORDS_TO_PLACE:
            return False
        branch, urgency, self._danger = self._place(said)
        if branch:
            self._write("understanding", branch=branch, urgency=urgency)
            self._event(
                "understanding", "branch", leaf=branch.subtype, confidence=branch.confidence
            )
        if self._danger:
            self._event("safety", "danger_check", leaf=self._danger)
            await self._say(phrase("danger_check", self.case.language))
            return True
        return False

    def _place(self, said: str) -> tuple[Branch | None, Urgency | None, str | None]:
        """Situación nueva, si mejora la que había, y el peligro que conviene preguntar."""
        reading = self._understanding.read(said)
        branch, urgency, danger = reading.branch, reading.urgency, None
        if reading.danger >= self._settings.danger or urgency == "emergency":
            chances = self._understanding.probabilities([said])[0]
            leaf = max((item.id for item in self._pack.safety), key=lambda i: chances.get(i, 0.0))
            # Si dice que no hay peligro, queda la situación común más parecida.
            usual = {
                i: p
                for i, p in chances.items()
                if i != NONE and self._leaves[i][1].urgency != "emergency"
            }
            best = max(usual, key=usual.__getitem__)
            category, item = self._leaves[best]
            branch = Branch(category=category, subtype=best, confidence=usual[best])
            urgency = item.urgency
            if leaf not in self._cleared:
                danger = leaf
        known = self.case.branch
        if branch and known and branch.confidence <= known.confidence:
            branch = None
        return branch, urgency, danger

    def _new_language(self, said: str, heard: str) -> Language | None:
        """El idioma al que hay que pasar. Con muy pocas palabras no se cambia."""
        spoke = any(item.speaker == "caller" for item in self.turns)
        least = MIN_WORDS if spoke else MIN_WORDS_FIRST
        if heard == self.case.language or len(said.split()) < least:
            return None
        return next((item for item in self._pack.manifest.languages if item == heard), None)

    def _relocate(self, heard: Heard) -> None:
        """La segunda lectura corrige la situación que puso el clasificador."""
        branch = next_branch(self.case, heard)
        if branch and branch != self.case.branch:
            self._write("understanding", branch=branch, urgency=heard.urgency)
            self._event(
                "understanding", "branch", leaf=branch.subtype, confidence=branch.confidence
            )

    async def _switch_language(self, language: str) -> None:
        known = next((item for item in self._pack.manifest.languages if item == language), None)
        if known is None or known == self.case.language:
            return
        self._write("perception", language=known)
        self._event("perception", "language", language=known)
        await self._use_voice()

    async def _use_voice(self, voice: VoiceChoice | None = None) -> None:
        if voice is None:
            # Quien pidió hablar despacio lo sigue necesitando con el siguiente especialista.
            situation = "hard_of_hearing" if self.case.voice.pace == "slow" else "default"
            role, language = self.case.active_specialist, self.case.language
            voice = choose_voice(self._pack, role, language, situation)
        self._write("voice", voice=voice)
        self._event("voice", "voice", voice_id=voice.voice_id, reason=voice.reason)
        await self._speak_as_chosen()

    async def _speak_as_chosen(self) -> None:
        voice = self.case.voice
        await self._line.speak_as(self.case.language, voice.voice_id, voice.pace)

    async def _voice_asked(self, said: str) -> bool:
        """Pidió otra voz o más despacio. Verdadero si no dijo nada más y ya se le contestó."""
        asked = voice_request(said)
        if asked is None:
            return False
        role, language = self.case.active_specialist, self.case.language
        if asked.kind == "slower":
            await self._use_voice(choose_voice(self._pack, role, language, "hard_of_hearing"))
        else:
            await self._use_voice(another_voice(self._pack, language, self.case.voice))
        if not asked.alone:
            return False
        last = next((item.text for item in self.turns[::-1] if item.speaker == "koro"), "")
        await self._say(f"{phrase(asked.kind, language)} {last}".strip())
        return True

    async def _recognize(self, past: Remembered) -> None:
        """Idioma y ritmo de la última vez, desde el saludo. Los casos esperan al PIN."""
        self.history = past.for_the_model()
        slow = past.pace == "slow"
        known = past.language in self._pack.manifest.languages
        if not slow and (not known or past.language == self.case.language):
            return
        if known:
            self._write("perception", language=past.language)
        situation = "hard_of_hearing" if slow else "default"
        await self._use_voice(choose_voice(self._pack, "reception", self.case.language, situation))

    # Herramientas

    async def _execute(
        self,
        tool: str,
        args: dict[str, JsonValue],
        role: Role,
        *,
        item: str = "",
        watch: bool = True,
    ) -> ToolResult:
        request = ToolRequest(
            case_id=self.case.case_id,
            tool=tool,
            args=args,
            # Sin el paso: repetirla desde otro, o tras una reconexión, no repite el efecto.
            idempotency_key=idempotency_key(self.case.case_id, "call", tool, item),
            requested_by=role,
        )
        result = await self._gate.execute(request, self.case)
        await self._learned(tool, result)
        if watch and result.status == "pending" and result.operation_id:
            self._spawn(self._follow(tool, result.operation_id))
        return result

    async def _follow(self, tool: str, operation_id: UUID) -> None:
        """Espera el desenlace y despierta la conversación para contarlo."""
        self._pending += 1
        try:
            done = await self._gate.wait(
                self.case.case_id, operation_id, self._settings.check_every
            )
        finally:
            self._pending -= 1
        await self._learned(tool, done.result)
        # Si ya contó dónde está, que el enlace no haya servido no es noticia.
        told = tool == "pedir_ubicacion" and "location" in self.case.fields
        if self._exit is None and (done.result.verified or not told):
            self._wake.set()

    async def _learned(self, tool: str, result: ToolResult) -> None:
        self._results.pop(tool, None)
        self._results[tool] = ToolOutcome(tool=tool, result=result)
        if tool == "pedir_ubicacion" and result.verified:
            self._located(result)
        await self._sync_actions()

    def _located(self, result: ToolResult) -> None:
        """El punto que compartió vale más que lo que dijo, salvo que la orden ya haya salido."""
        if any(action.tool in ORDERS and action.verified for action in self.case.actions):
            return
        self._from_tool("location", result)

    def _from_tool(self, name: str, result: ToolResult) -> None:
        if isinstance(value := result.data.get(name), str):
            found = FieldValue(value=value, source="tool", confirmed=True)
            self._write("specialist", fields=self.case.fields | {name: found})

    async def _sync_actions(self) -> None:
        actions = await self._gate.actions(self.case.case_id)
        if self.case.task_status == "verified_done":  # Puede haber empezado otra acción.
            self._write("director", task_status="open")
        self._write("tools", actions=actions)
        branch = self.case.branch
        found = self._leaves.get(branch.subtype or "") if branch else None
        if found is None or self.case.task_status != "open":
            return
        verified = {action.tool for action in actions if action.verified}
        required = set(found[1].required_actions)
        if required <= verified and not any(action.status == "pending" for action in actions):
            self._write("director", task_status="verified_done")
            self._event("director", "verified_done", leaf=found[1].id)

    async def _lookup(self) -> None:
        await self._execute("buscar_cliente", {}, "reception")

    # PIN

    async def _pin_paused(self) -> None:
        await asyncio.sleep(self._settings.pin_pause)
        await self._submit_pin()

    async def _submit_pin(self) -> None:
        pin, self._pin = self._pin, ""
        if len(pin) in PIN_LENGTH:
            self._spawn(self._check_pin(pin))
        else:
            await self._say(phrase("ask_pin", self.case.language))

    async def _check_pin(self, pin: str) -> None:
        role = self.case.active_specialist
        result = await self._execute("verificar_pin", {"pin": pin}, role)
        if self._exit or self.over:
            return
        if result.verified:
            self._write("telephony", verified=True)
            self._from_tool(self._pack.manifest.identity_field, result)
            steps = self._manuals[role].steps
            if self.step == "verify" and self.step in steps[:-1]:
                self.step = steps[steps.index("verify") + 1]
        elif result.data.get("attempts_left") == 0:
            await self._stop_speaking()
            await self._say(phrase("to_human", self.case.language))
            self._leave_to_human()
            return
        self._wake.set()

    # Sonido

    async def _say(self, text: str, *, interruptible: bool = True) -> None:
        """Una frase completa del director."""
        self._remember("koro", text)
        await self._sound(text, last=True, interruptible=interruptible)

    async def _sound(self, text: str, *, last: bool = False, interruptible: bool = True) -> None:
        if self._heard_at is not None:
            waited = round((_clock() - self._heard_at) * 1000)
            self._heard_at = None
            self._event("runtime", "first_speech", waited)
        seconds = len(text) / self._settings.chars_per_second
        self._quiet_at = max(self._quiet_at, _clock()) + seconds
        await self._line.say(text + " ", last=last, interruptible=interruptible)

    async def _fill(self) -> None:
        """La frase de espera. En turnos seguidos cansa: ahí solo suena si de verdad tarda."""
        if self._turn - self._filler_turn <= 1:
            await asyncio.sleep(self._settings.filler_again)
        self._filler_turn = self._turn
        self._fillers += 1
        await self._sound(filler(self.case.language, self._fillers - 1))

    async def _stop_speaking(self) -> None:
        if self._speaking and not self._speaking.done():
            self._speaking.cancel()
            await asyncio.wait({self._speaking})

    async def _keep_company(self) -> None:
        """Mientras algo sigue en curso, que no haya un silencio largo."""
        while True:
            await asyncio.sleep(min(1.0, self._settings.hold_after))
            silence = _clock() - self._quiet_at
            if self._pending and self._speaking is None and silence >= self._settings.hold_after:
                await self._sound(phrase("hold", self.case.language), last=True)

    # Interno

    def _remember(self, speaker: Literal["caller", "koro"], text: str, **more: Any) -> None:
        role = self.case.active_specialist if speaker == "koro" else None
        if speaker == "caller":
            text = self._masked(text)
        self.turns.append(
            Utterance(
                speaker=speaker,
                role=role,
                text=text,
                language=self.case.language,
                at=self._now(),
                **more,
            )
        )
        self._changed.set()

    def _masked(self, said: str) -> str:
        """Sin PIN, tarjetas ni teléfonos: va al modelo y queda guardado."""
        return mask(said, expects_pin=self.step == "verify")

    async def _keep_saved(self) -> None:
        """Guarda aparte, sin frenar el turno. Varios cambios seguidos se guardan una vez."""
        while True:
            await self._changed.wait()
            self._changed.clear()
            await self._save()

    def _state(self) -> CallState:
        return CallState(case=self.case, step=self.step, turns=self.turns, history=self.history)

    async def _save(self) -> None:
        if self._store is None:
            return
        try:
            async with asyncio.timeout(SAVE_SECONDS):
                await self._store.put(self._state())
        except Exception as error:
            log.warning("no se pudo guardar la llamada: %s", type(error).__name__)

    def _write(self, layer: Layer, **changes: Any) -> None:
        self.case = self.case.updated_by(layer, **changes)
        self._changed.set()

    def _spawn(self, work: Any) -> asyncio.Task[None]:
        task: asyncio.Task[None] = asyncio.create_task(work)
        self._background.add(task)
        task.add_done_callback(self._finished)
        return task

    def _finished(self, task: asyncio.Task[None]) -> None:
        self._background.discard(task)
        if not task.cancelled() and (error := task.exception()):
            log.error("una tarea de la llamada falló: %s", type(error).__name__)

    def _tool_event(
        self, _: UUID, kind: str, latency_ms: int, payload: dict[str, JsonValue]
    ) -> None:
        self._event("tools", kind, latency_ms, **payload)

    def _event(
        self, layer: Layer, kind: str, latency_ms: int | None = None, **payload: JsonValue
    ) -> None:
        if self._emit is None:
            return
        self._emit(
            KoroEvent(
                event_id=uuid4(),
                case_id=self.case.case_id,
                contact_id=self.case.contacts[-1].contact_id if self.case.contacts else None,
                turn=self._turn,
                ts=self._now(),
                layer=layer,
                kind=kind,
                latency_ms=latency_ms,
                payload=payload,
                pack_version=self.case.pack_version,
            )
        )


def _clock() -> float:
    return asyncio.get_running_loop().time()
