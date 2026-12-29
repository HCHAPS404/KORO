"""HTTP y WebSocket para Twilio.

- `POST /voice`: entra una llamada; responde el TwiML que abre la sesión.
- `WS /relay`: la conversación.
- `POST /voice/after`: la sesión terminó; pasa a una persona o cuelga.

El panel está en `panel.py`.
"""

import asyncio
import logging
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import FastAPI, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from koro.contracts import CaseFile, KoroEvent, Pack
from koro.contracts.common import Language
from koro.director import Brain, Director, Settings, Understanding
from koro.memory import CallerHistory, CallState, CallStore, Remembered
from koro.telephony import relay
from koro.telephony.timing import Stopwatch
from koro.tools import Ledger
from koro.tools.catalog import Server
from koro.tools.gate import Connection

from .limits import CallCounter, LocalCounter, too_many
from .panel import Panel
from .session import TwilioLine, caller, cancel, new_case, receive

log = logging.getLogger(__name__)
events = logging.getLogger("koro.events")

MAX_RETRIES = 2
"""Veces que se vuelve a abrir la sesión de una llamada que falló."""


@dataclass(frozen=True)
class Config:
    public_url: str
    """https://… tal como la conoce Twilio: con ella se calcula la firma."""
    auth_token: str | None = field(repr=False)
    """None solo en la propia máquina: cualquiera podría llamar al servidor."""
    human_number: str | None = field(default=None, repr=False)
    max_calls: int = 20
    panel_key: str | None = field(default=None, repr=False)
    """Con ella, el panel muestra lo que se dijo. Sin ella, solo qué decidió e hizo KORO."""
    calls_per_day: int = 5
    """Por número que llama. Con 0 no hay tope."""
    calls_total: int = 100
    """Entre todos los números, al día: el freno al gasto. Con 0 no hay tope."""
    language: Language = "en"
    """En cuál se saluda. Si le hablan en otro, KORO cambia."""
    off: bool = False
    """El interruptor: no se abre ninguna sesión nueva."""


@dataclass(frozen=True)
class Services:
    """Lo que comparten todas las llamadas de un sector."""

    pack: Pack
    folder: Path
    new_brain: Callable[[], Brain]
    """Uno por llamada."""
    understanding: Understanding
    servers: Mapping[Server, Connection]
    ledger: Ledger
    calls: CallStore
    settings: Settings = Settings()  # noqa: RUF009  Es inmutable.
    emit: Callable[[KoroEvent], None] = lambda event: events.info(event.model_dump_json())
    history: CallerHistory | None = None
    """Sin Postgres, KORO no recuerda llamadas anteriores."""
    counter: CallCounter = field(default_factory=LocalCounter)
    others: Mapping[str, "Services"] = field(default_factory=dict)
    """Los otros sectores, por el número que se marcó."""

    def dialed(self, number: str) -> "Services":
        return self.others.get(number.strip(), self)


type Open = Callable[[], AbstractAsyncContextManager[Services]]


def create_app(config: Config, open_services: Open) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with open_services() as services:
            app.state.services = services
            yield

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    # El panel vive en otra dirección. No usa cookies: la llave va en una cabecera.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["GET"],
        allow_headers=["Authorization"],
    )
    panel = Panel(config.panel_key, trusted=config.auth_token is None)
    app.state.panel = panel
    app.include_router(panel.router)
    base = config.public_url.rstrip("/")
    socket_url = "ws" + base.removeprefix("http") + "/relay"
    calls: dict[str, asyncio.Task[None]] = {}

    def trusted(url: str, params: Mapping[str, str], signature: str | None) -> bool:
        if config.auth_token is None:
            return True
        return bool(signature) and relay.signed_by_twilio(
            config.auth_token, url, params, signature or ""
        )

    async def check(request: Request) -> None:
        form = {name: str(value) for name, value in (await request.form()).items()}
        query = f"?{request.url.query}" if request.url.query else ""
        if not trusted(
            base + request.url.path + query, form, request.headers.get("x-twilio-signature")
        ):
            raise HTTPException(403)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/voice")
    async def voice(request: Request) -> Response:
        await check(request)
        form = await request.form()
        sender = str(form.get("From", ""))
        services = app.state.services.dialed(str(form.get("To", "")))
        if config.off:
            return _xml(relay.sorry_twiml("off", config.human_number))
        if len(calls) >= config.max_calls:
            return _xml(relay.sorry_twiml("busy", config.human_number))
        # Un solo contador y un solo día para todos los sectores.
        main: Services = app.state.services
        today = datetime.now(ZoneInfo(main.pack.manifest.timezone))
        caller_id = caller(sender, config.auth_token or "local").caller_id
        limits = config.calls_per_day, config.calls_total
        if await too_many(main.counter, sender, caller_id, today, *limits):
            return _xml(relay.sorry_twiml("limit", config.human_number))
        return _xml(relay.twiml(services.pack, socket_url, f"{base}/voice/after", config.language))

    @app.post("/voice/after")
    async def after(request: Request, retry: int = 0) -> Response:
        await check(request)
        form = await request.form()
        handed = bool(form.get("HandoffData"))
        failed = form.get("SessionStatus") == "failed" and form.get("CallStatus") == "in-progress"
        if failed and not handed:
            if retry < MAX_RETRIES:
                action = f"{base}/voice/after?retry={retry + 1}"
                services = app.state.services.dialed(str(form.get("To", "")))
                return _xml(relay.twiml(services.pack, socket_url, action, config.language))
            handed = True  # KORO no pudo volver: que siga una persona.
        return _xml(relay.after_twiml(config.human_number if handed else None))

    @app.websocket("/relay")
    async def conversation(socket: WebSocket) -> None:
        if not trusted(socket_url, {}, socket.headers.get("x-twilio-signature")):
            await socket.close(1008)
            return
        if len(calls) >= config.max_calls:
            await socket.close(1013)
            return
        await socket.accept()
        try:
            setup = await receive(socket)
            if not isinstance(setup, relay.Setup):
                await socket.close(1002)
                return
            # Twilio puede reconectar antes de que se note que la conexión vieja murió.
            if old := calls.get(setup.callSid):
                await cancel(old)
            serving = asyncio.create_task(
                _serve(
                    socket,
                    setup,
                    app.state.services.dialed(setup.to),
                    config,
                    panel,
                )
            )
            calls[setup.callSid] = serving
            try:
                await serving
            except asyncio.CancelledError:
                if not serving.cancelled():
                    await cancel(serving)
                    raise
            finally:
                if calls.get(setup.callSid) is serving:
                    del calls[setup.callSid]
        except WebSocketDisconnect:
            pass

    return app


async def _serve(
    socket: WebSocket, setup: relay.Setup, services: Services, config: Config, panel: Panel
) -> None:
    watch = Stopwatch()
    line = TwilioLine(socket, watch)
    case = new_case(services.pack, setup, config.auth_token or "local", config.language)
    before = await _saved(services.calls, case.case_id)
    followed = panel.follow(services.pack, services.calls, services.ledger)

    def emit(event: KoroEvent) -> None:
        services.emit(event)
        followed.event(event)

    director = Director(
        services.pack,
        services.folder,
        case,
        line,
        services.new_brain(),
        services.understanding,
        services.servers,
        services.ledger,
        store=followed,
        settings=services.settings,
        emit=emit,
    )
    running = asyncio.create_task(director.run())
    try:
        if before:
            await director.resume(before)
        else:
            await director.start(await _recalled(services, case))
        while True:
            message = await receive(socket)
            match message:
                case relay.Prompt():
                    if message.last:
                        watch.prompted()
                    language = relay.language_of(message.lang)
                    await director.heard(message.voicePrompt, language, final=message.last)
                case relay.Dtmf():
                    await director.digit(message.digit)
                case relay.Interrupt():
                    await director.interrupted(message.utteranceUntilInterrupt)
                case relay.Info():
                    watch.speaker(message.name, message.on)
                case relay.Problem():
                    log.warning("Twilio avisó de un error: %s", message.description)
                case _:
                    pass
    finally:
        line.closed()
        log.info(watch.summary())
        await cancel(running)
        await director.close()
        await _remembered(services, director)


async def _saved(calls: CallStore, case_id: UUID) -> CallState | None:
    """La llamada, si venía de antes. Si Redis falla, se atiende como nueva."""
    try:
        async with asyncio.timeout(1):
            return await calls.get(case_id)
    except Exception as error:
        log.warning("no se pudo leer la llamada: %s", type(error).__name__)
        return None


async def _recalled(services: Services, case: CaseFile) -> Remembered | None:
    """Antes del saludo, y sin hacerlo esperar."""
    if services.history is None:
        return None
    try:
        async with asyncio.timeout(0.5):
            return await services.history.recall(case.caller.caller_id, case.pack_id)
    except Exception as error:
        log.warning("no se pudo leer el historial: %s", type(error).__name__)
        return None


async def _remembered(services: Services, director: Director) -> None:
    if services.history is None:
        return
    try:
        async with asyncio.timeout(5):
            await services.history.remember(director.case, director.numbers, datetime.now(UTC))
    except Exception as error:
        log.warning("no se pudo guardar el historial: %s", type(error).__name__)


def _xml(body: str) -> Response:
    return Response(body, media_type="application/xml")
