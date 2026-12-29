"""Una conexión de Conversation Relay: traduce entre Twilio y el director."""

import asyncio
import hashlib
import hmac
import json
import logging
import re
from datetime import UTC, datetime
from typing import Any
from uuid import NAMESPACE_URL, uuid4, uuid5

from fastapi import WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from koro.contracts import CallerRef, CaseFile, Contact, Pack
from koro.contracts.common import Language, Pace
from koro.director.phrases import is_filler
from koro.telephony import relay
from koro.telephony.timing import Stopwatch
from koro.voice import choose_voice

log = logging.getLogger(__name__)

_INTERNAL_ID = re.compile(r"^[a-z][a-z0-9_]*$")


class TwilioLine:
    """La parte de la línea que usa el director. Si la llamada se cortó, no hace nada."""

    def __init__(self, socket: WebSocket, watch: Stopwatch) -> None:
        self._socket, self._watch = socket, watch
        self._open = True

    async def say(self, text: str, *, last: bool, interruptible: bool = True) -> None:
        if text.strip():
            self._watch.replied(filler=is_filler(text))
        await self._send(relay.text(text, last=last, interruptible=interruptible))

    async def speak_as(self, language: Language, voice_id: str, pace: Pace) -> None:
        await self._send(relay.speak_as(language, voice_id, pace))

    async def end(self, handoff: dict[str, str]) -> None:
        await self._send(relay.end(json.dumps(handoff) if handoff else ""))

    def closed(self) -> None:
        self._open = False

    async def _send(self, message: dict[str, Any]) -> None:
        if not self._open:
            return
        try:
            await self._socket.send_json(message)
        except (WebSocketDisconnect, RuntimeError):
            self._open = False


async def receive(socket: WebSocket) -> relay.Inbound | None:
    """El siguiente mensaje, o None si no se entiende. Lanza WebSocketDisconnect al colgar."""
    raw = await socket.receive_text()
    try:
        return relay.INBOUND.validate_json(raw)
    except ValidationError:
        log.warning("mensaje de Twilio que no se entiende")
        return None


def new_case(pack: Pack, setup: relay.Setup, secret: str, greets_in: Language) -> CaseFile:
    now = datetime.now(UTC)
    language = relay.first_language(pack, greets_in)
    return CaseFile(
        # Si la conexión se cae y vuelve, Twilio manda el mismo callSid: es el mismo caso.
        case_id=uuid5(NAMESPACE_URL, f"koro:{setup.callSid}"),
        pack_id=pack.manifest.id,
        pack_version=pack.manifest.version,
        contacts=[
            Contact(
                contact_id=uuid4(),
                channel="voice_inbound",
                provider_sid=setup.callSid,
                started_at=now,
            )
        ],
        caller=caller(setup.sender, secret),
        language=language,
        voice=choose_voice(pack, "reception", language),
    )


def caller(sender: str, secret: str) -> CallerRef:
    """El teléfono no entra al expediente: queda un id que no se puede revertir sin la llave.

    El simulador llama con el id de un cliente inventado; un teléfono real nunca tiene esa forma.
    """
    if _INTERNAL_ID.match(sender):
        return CallerRef(caller_id=sender)
    digest = hmac.new(secret.encode(), sender.encode(), hashlib.sha256).hexdigest()
    digits = re.sub(r"\D", "", sender)
    masked = f"***{digits[-4:]}" if len(digits) >= 8 else None
    return CallerRef(caller_id=f"c_{digest[:24]}", phone_masked=masked)


async def cancel(task: "asyncio.Task[None]") -> None:
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
