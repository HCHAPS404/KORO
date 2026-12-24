"""HTTP y WebSocket para Twilio.

- `POST /voice`: entra una llamada; responde el TwiML que abre la sesión.
- `WS /relay`: la conversación.
- `POST /voice/after`: la sesión terminó; pasa a una persona o cuelga.
"""

import asyncio
import logging
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response, WebSocket, WebSocketDisconnect

from koro.contracts import KoroEvent, Pack
from koro.director import Brain, Director, Settings, Understanding
from koro.telephony import relay
from koro.telephony.timing import Stopwatch
from koro.tools import Ledger
from koro.tools.catalog import Server
from koro.tools.gate import Connection

from .session import TwilioLine, cancel, new_case, receive

log = logging.getLogger(__name__)
events = logging.getLogger("koro.events")


@dataclass(frozen=True)
class Config:
    public_url: str
    """https://… tal como la conoce Twilio: con ella se calcula la firma."""
    auth_token: str | None = field(repr=False)
    """None solo en la propia máquina: cualquiera podría llamar al servidor."""
    human_number: str | None = field(default=None, repr=False)
    max_calls: int = 20


@dataclass(frozen=True)
class Services:
    """Lo que comparten todas las llamadas."""

    pack: Pack
    folder: Path
    new_brain: Callable[[], Brain]
    """Uno por llamada."""
    understanding: Understanding
    servers: Mapping[Server, Connection]
    ledger: Ledger
    settings: Settings = Settings()  # noqa: RUF009  Es inmutable.
    emit: Callable[[KoroEvent], None] = lambda event: events.info(event.model_dump_json())


type Open = Callable[[], AbstractAsyncContextManager[Services]]


def create_app(config: Config, open_services: Open) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with open_services() as services:
            app.state.services = services
            yield

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    base = config.public_url.rstrip("/")
    socket_url = "ws" + base.removeprefix("http") + "/relay"
    calls: set[str] = set()

    def trusted(url: str, params: Mapping[str, str], signature: str | None) -> bool:
        if config.auth_token is None:
            return True
        return bool(signature) and relay.signed_by_twilio(
            config.auth_token, url, params, signature or ""
        )

    async def check(request: Request) -> None:
        form = {name: str(value) for name, value in (await request.form()).items()}
        if not trusted(base + request.url.path, form, request.headers.get("x-twilio-signature")):
            raise HTTPException(403)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/voice")
    async def voice(request: Request) -> Response:
        await check(request)
        pack = app.state.services.pack
        return _xml(relay.twiml(pack, socket_url, f"{base}/voice/after"))

    @app.post("/voice/after")
    async def after(request: Request) -> Response:
        await check(request)
        handed = bool((await request.form()).get("HandoffData"))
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
            calls.add(setup.callSid)
            try:
                await _serve(socket, setup, app.state.services, config.auth_token or "local")
            finally:
                calls.discard(setup.callSid)
        except WebSocketDisconnect:
            pass

    return app


async def _serve(socket: WebSocket, setup: relay.Setup, services: Services, secret: str) -> None:
    watch = Stopwatch()
    line = TwilioLine(socket, watch)
    director = Director(
        services.pack,
        services.folder,
        new_case(services.pack, setup, secret),
        line,
        services.new_brain(),
        services.understanding,
        services.servers,
        services.ledger,
        settings=services.settings,
        emit=services.emit,
    )
    running = asyncio.create_task(director.run())
    try:
        await director.start()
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


def _xml(body: str) -> Response:
    return Response(body, media_type="application/xml")
