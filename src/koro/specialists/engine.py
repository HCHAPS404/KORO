"""Un turno: modelo rápido, plazo, respaldo y frases en streaming. RF-07 y RNF-02."""

import asyncio
import logging
from collections.abc import AsyncGenerator, Callable
from contextlib import aclosing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo

from anthropic import APIError, AsyncAnthropic
from pydantic import ValidationError

from koro.contracts import ActionProposal, Pack, TurnInput, TurnOutput
from koro.contracts.common import HandoffTarget, Role
from koro.tools.catalog import CATALOG

from .fixed import fixed_output
from .prompt import Brief, build_brief, build_turn
from .reader import TurnReader

type Tier = Literal["fast", "capable"]

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Settings:
    models: dict[Tier, str]
    waiting_after: float = 0.65
    """Sin primer token a este plazo, se avisa para que suene una frase de espera (RNF-02)."""
    backup_after: dict[Tier, float] | None = None
    """Cuándo arranca el otro modelo. El capaz piensa antes de escribir y necesita más."""
    give_up_after: float = 8.0

    def backup_for(self, tier: Tier) -> float:
        return (self.backup_after or _BACKUP_AFTER)[tier]


DEFAULTS = Settings(models={"fast": "claude-haiku-5-5", "capable": "claude-sonnet-5-6"})
_BACKUP_AFTER: dict[Tier, float] = {"fast": 1.2, "capable": 3.0}

FIXED = "fixed"
"""`model` de una frase fija del manual, que no pasa por Claude."""


@dataclass(frozen=True)
class Waiting:
    """Todavía no hay respuesta: que suene una frase de espera."""


@dataclass(frozen=True)
class Header:
    """Llega antes de la primera frase, para que el director la valide."""

    confidence: float
    handoff_request: HandoffTarget | None
    action: ActionProposal | None
    model: str


@dataclass(frozen=True)
class Sentence:
    """Una frase completa. La guardia la revisa antes de que suene."""

    text: str


@dataclass(frozen=True)
class Finished:
    output: TurnOutput
    model: str
    first_token_ms: int
    total_ms: int
    input_tokens: int
    cached_tokens: int
    output_tokens: int


@dataclass(frozen=True)
class Failed:
    """No hay turno completo. Si ya sonó alguna frase, no se registra ningún dato."""

    reason: str


type TurnEvent = Waiting | Header | Sentence | Finished | Failed


@dataclass(frozen=True)
class _FirstToken:
    pass


class SpecialistEngine:
    """Uno por paquete. Conserva el cliente, y con él la conexión, entre llamadas."""

    def __init__(
        self,
        pack: Pack,
        folder: Path,
        client: AsyncAnthropic,
        settings: Settings = DEFAULTS,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        # Los reintentos son de este módulo: los del SDK esperan demasiado para una llamada.
        quick = client.with_options(max_retries=0, timeout=settings.give_up_after)
        self._messages: Any = quick.messages  # La petición se arma como dict; mypy no la sigue.
        self._pack = pack
        self.settings = settings
        self._now = now
        self._zone = ZoneInfo(pack.manifest.timezone)
        self._briefs: dict[Role, Brief] = {
            item.role: build_brief(pack, folder, item.role)
            for item in pack.manifest.specialists
            if item.role != "safety"
        }

    async def warm(self, role: Role, tier: Tier = "fast") -> None:
        """Deja listos conexión, instrucciones en caché y esquema antes del primer turno."""
        request = self._request(self._briefs[role], "Hola.", tier) | {"max_tokens": 1}
        try:
            await self._messages.create(**request)
        except APIError as error:
            log.warning("no se pudo precalentar %s: %s", role, type(error).__name__)

    def local_time(self) -> datetime:
        return self._now().astimezone(self._zone)

    def message(self, turn: TurnInput, now: datetime) -> str:
        return build_turn(self._pack, turn, now)

    async def turn(
        self, turn: TurnInput, *, backup: bool = True, note: str = ""
    ) -> AsyncGenerator[TurnEvent]:
        """Termina siempre con Finished o Failed. Cerrarlo antes corta la petición al modelo.

        `note` dice qué se corrige de un intento anterior que la guardia no dejó sonar.
        """
        brief = self._briefs.get(turn.specialist)
        if brief is None:
            raise ValueError(f"{turn.specialist} no pasa por el modelo")
        if not note and (output := fixed_output(turn, brief.phrases)):
            yield Header(output.confidence, None, None, FIXED)
            for text in TurnReader().rest(output.say):
                yield Sentence(text)
            yield Finished(output, FIXED, 0, 0, 0, 0, 0)
            return
        message = build_turn(self._pack, turn, self.local_time(), note)
        order: list[Tier] = ["fast", "capable"]
        order.sort(key=lambda tier: tier != turn.model_tier)

        loop = asyncio.get_running_loop()
        start = loop.time()
        waiting_at = start + self.settings.waiting_after
        backup_at = start + self.settings.backup_for(turn.model_tier)
        give_up_at = start + self.settings.give_up_after

        events: asyncio.Queue[tuple[Tier, TurnEvent | _FirstToken]] = asyncio.Queue()
        running: dict[Tier, asyncio.Task[None]] = {}
        pending = order if backup else order[:1]
        winner: Tier | None = None
        heard = waited = False
        reason = "timeout"

        def launch() -> None:
            tier = pending.pop(0)
            running[tier] = asyncio.create_task(
                self._attempt(tier, brief, message, turn, events, start)
            )

        launch()
        try:
            while True:
                marks = [give_up_at]
                if not heard and not waited:
                    marks.append(waiting_at)
                if not heard and pending:
                    marks.append(backup_at)
                try:
                    async with asyncio.timeout_at(min(marks)):
                        tier, event = await events.get()
                except TimeoutError:
                    now = loop.time()
                    if now >= give_up_at:
                        yield Failed("timeout")
                        return
                    if now >= backup_at and not heard and pending:
                        launch()
                    if now >= waiting_at and not heard and not waited:
                        waited = True
                        yield Waiting()
                    continue

                if winner not in (None, tier):
                    continue
                match event:
                    case _FirstToken():
                        heard = True
                    case Failed():
                        reason = event.reason
                        log.warning("%s falló en %s: %s", turn.specialist, tier, reason)
                        running.pop(tier)
                        if winner == tier:
                            yield event
                            return
                        heard = False
                        if pending:
                            launch()
                        elif not running:
                            yield Failed(reason)
                            return
                    case Header():
                        winner = tier
                        for other, task in running.items():
                            if other != tier:
                                task.cancel()
                        yield event
                    case Finished():
                        yield event
                        return
                    case _:
                        yield event
        finally:
            for task in running.values():
                task.cancel()
            await asyncio.gather(*running.values(), return_exceptions=True)

    async def _attempt(
        self,
        tier: Tier,
        brief: Brief,
        message: str,
        turn: TurnInput,
        events: "asyncio.Queue[tuple[Tier, TurnEvent | _FirstToken]]",
        start: float,
    ) -> None:
        try:
            async with aclosing(self._stream(tier, brief, message, turn, start)) as stream:
                async for event in stream:
                    events.put_nowait((tier, event))
        except _Rejected as error:
            events.put_nowait((tier, Failed(error.reason)))
        except Exception as error:
            # Solo el tipo: el mensaje podría traer datos de quien llama.
            events.put_nowait((tier, Failed(type(error).__name__)))

    async def _stream(
        self, tier: Tier, brief: Brief, message: str, turn: TurnInput, start: float
    ) -> AsyncGenerator[TurnEvent | _FirstToken]:
        clock = asyncio.get_running_loop().time
        request = self._request(brief, message, tier)
        reader = TurnReader()
        first_token: float | None = None
        announced = False
        async with self._messages.stream(**request) as stream:
            async for event in stream:
                if event.type != "text":
                    continue
                if first_token is None:
                    first_token = clock()
                    yield _FirstToken()
                sentences = reader.feed(event.text)
                if reader.header and not announced:
                    announced = True
                    yield _header(reader.header, brief, turn, request["model"])
                for text in sentences:
                    yield Sentence(text)
            final = await stream.get_final_message()

        if final.stop_reason != "end_turn":
            raise _Rejected(final.stop_reason or "no_stop_reason")
        output = _output(reader.raw, brief)
        if not announced:
            yield _header(output.model_dump(), brief, turn, request["model"])
        for text in reader.rest(output.say):
            yield Sentence(text)
        yield Finished(
            output=output,
            model=final.model,
            first_token_ms=round(((first_token or clock()) - start) * 1000),
            total_ms=round((clock() - start) * 1000),
            input_tokens=final.usage.input_tokens + (final.usage.cache_creation_input_tokens or 0),
            cached_tokens=final.usage.cache_read_input_tokens or 0,
            output_tokens=final.usage.output_tokens,
        )

    def _request(self, brief: Brief, message: str, tier: Tier) -> dict[str, Any]:
        request: dict[str, Any] = {
            "model": self.settings.models[tier],
            # El capaz siempre piensa antes de escribir, y eso cuenta en el tope.
            "max_tokens": 800 if tier == "fast" else 4000,
            "system": [
                {"type": "text", "text": brief.system, "cache_control": {"type": "ephemeral"}}
            ],
            "messages": [{"role": "user", "content": message}],
            "output_config": {
                "effort": "low",
                "format": {"type": "json_schema", "schema": brief.schema},
            },
        }
        if tier == "fast":
            request["thinking"] = {"type": "disabled"}
        return request


class _Rejected(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _header(data: dict[str, Any], brief: Brief, turn: TurnInput, model: str) -> Header:
    """El esquema ya lo impide, pero el permiso se comprueba aquí, no se supone."""
    try:
        head = TurnOutput.model_validate(
            {name: data[name] for name in ("confidence", "handoff_request", "action")}
            | {"say": "", "fields_filled": [], "next_step": turn.manual_step}
        )
    except ValidationError:
        raise _Rejected("invalid_output") from None
    head = _tidy(head)
    if head.handoff_request and head.handoff_request not in brief.handoffs:
        raise _Rejected("handoff_not_allowed")
    if head.action and head.action.tool not in brief.tools & set(turn.allowed_tools):
        raise _Rejected("tool_not_allowed")
    return Header(head.confidence, head.handoff_request, head.action, model)


def _output(raw: str, brief: Brief) -> TurnOutput:
    try:
        output = TurnOutput.model_validate_json(raw)
    except ValidationError:
        raise _Rejected("invalid_output") from None
    unknown = {item.name for item in output.fields_filled} - brief.fields
    if unknown or output.next_step not in brief.steps or not output.say.strip():
        raise _Rejected("invalid_output")
    return _tidy(output)


def _tidy(output: TurnOutput) -> TurnOutput:
    """Quita argumentos que la herramienta no recibe: a veces el modelo repite ahí el expediente.

    La puerta negaría toda la acción por ellos, y esos datos los completa el servidor.
    """
    if output.action is None:
        return output
    known = CATALOG[output.action.tool].args.model_fields
    args = [item for item in output.action.args if item.name in known]
    return output.model_copy(update={"action": output.action.model_copy(update={"args": args})})
