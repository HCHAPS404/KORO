"""El teléfono de mentira: habla el protocolo de Twilio contra el servidor."""

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from time import perf_counter
from typing import Any
from uuid import uuid4

from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed

from koro.director.phrases import is_filler


@dataclass
class Heard:
    """Una intervención de KORO, tal como la oiría quien llama."""

    text: str
    voice: str | None
    waited_ms: int | None
    """Desde que quien llama terminó de hablar, si es la primera respuesta."""
    answered_ms: int | None = None
    """Lo mismo, hasta la primera frase que no es “un momento”."""


@dataclass
class Phone:
    socket: ClientConnection
    language: str
    heard: "asyncio.Queue[Heard | None]" = field(default_factory=asyncio.Queue)
    """None cuando la llamada terminó."""
    said: list[Heard] = field(default_factory=list)
    handoff: dict[str, Any] | None = None
    """Lo que KORO entrega al pasar la llamada a una persona."""
    voice: str | None = None
    _spoke_at: float | None = None
    _asked_at: float | None = None

    async def say(self, text: str, pause: float = 0) -> None:
        """Primero parciales que crecen, como los manda Twilio, y al final la frase entera.

        `pause`: segundos que tarda Twilio en confirmar que la persona terminó.
        """
        words = text.split()
        for count in range(2, len(words), 2):
            await self._send(self._prompt(" ".join(words[:count]), last=False))
        if pause:
            await self._send(self._prompt(text, last=False))
            await asyncio.sleep(pause)
        self._spoke_at = self._asked_at = perf_counter()
        await self._send(self._prompt(text, last=True))

    async def press(self, digits: str) -> None:
        for digit in digits:
            await self._send({"type": "dtmf", "digit": digit})
        self._spoke_at = self._asked_at = perf_counter()

    async def interrupt(self, sounded: str) -> None:
        await self._send(
            {
                "type": "interrupt",
                "utteranceUntilInterrupt": sounded,
                "durationUntilInterruptMs": 500,
            }
        )

    async def wait_for(self, words: str, timeout: float = 30) -> Heard:
        """La próxima intervención que traiga esas palabras."""
        async with asyncio.timeout(timeout):
            while heard := await self.heard.get():
                if words.lower() in heard.text.lower():
                    return heard
        raise ConnectionError(f"la llamada terminó sin decir {words!r}")

    def _prompt(self, text: str, *, last: bool) -> dict[str, Any]:
        return {"type": "prompt", "voicePrompt": text, "lang": self.language, "last": last}

    async def _send(self, message: dict[str, Any]) -> None:
        await self.socket.send(json.dumps(message))

    async def _listen(self) -> None:
        tokens: list[str] = []
        waited: int | None = None
        answered: int | None = None
        try:
            async for raw in self.socket:
                message = json.loads(raw)
                match message["type"]:
                    case "text":
                        if self._spoke_at is not None:
                            waited = round((perf_counter() - self._spoke_at) * 1000)
                            self._spoke_at = None
                        token = message["token"]
                        if self._asked_at is not None and token.strip() and not is_filler(token):
                            answered = round((perf_counter() - self._asked_at) * 1000)
                            self._asked_at = None
                        tokens.append(token)
                        if message["last"]:
                            heard = Heard("".join(tokens).strip(), self.voice, waited, answered)
                            tokens, waited, answered = [], None, None
                            if heard.text:
                                self.said.append(heard)
                                self.heard.put_nowait(heard)
                    case "language":
                        self.voice = message["voice"]
                    case "end":
                        self.handoff = json.loads(message.get("handoffData") or "{}")
                        return
        except ConnectionClosed:
            pass
        finally:
            self.heard.put_nowait(None)


@asynccontextmanager
async def call(
    url: str, caller: str = "caller_4b", language: str = "es", sid: str | None = None, to: str = ""
) -> AsyncIterator[Phone]:
    """Llama al servidor. `caller` es un cliente de seed.yaml o un teléfono inventado.
    Con el `sid` de otra llamada, es la misma que vuelve a conectar.
    """
    async with connect(url) as socket:
        phone = Phone(socket, language)
        setup = {
            "type": "setup",
            "sessionId": "VXsimulado",
            "callSid": sid or f"CAsimulado{uuid4().hex}",
            "from": caller,
            "to": to,
            "direction": "inbound",
            "customParameters": {},
        }
        await socket.send(json.dumps(setup))
        listening = asyncio.create_task(phone._listen())
        try:
            yield phone
        finally:
            listening.cancel()
            await asyncio.gather(listening, return_exceptions=True)
