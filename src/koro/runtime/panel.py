"""Las llamadas en vivo, para el panel. Diseño: specs/dashboard.md.

- `GET /panel/calls`: SSE. Al conectar manda las llamadas recientes; después, cada una que cambie.

Sin la llave del panel no sale nada que alguien haya dicho ni ningún dato suyo.
"""

import asyncio
import hmac
from collections.abc import AsyncGenerator, AsyncIterator, Callable, Mapping
from contextlib import aclosing
from datetime import UTC, datetime, timedelta
from typing import Final
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, JsonValue

from koro.contracts import KoroEvent, Pack
from koro.contracts.case import TaskStatus
from koro.contracts.common import HandoffTarget, Language, Layer, Pace, Role, Scalar, Urgency
from koro.contracts.tools import ToolStatus
from koro.memory import CallState, CallStore
from koro.memory.store import Change
from koro.packs import find_leaf
from koro.tools import Ledger

MAX_CALLS = 30
MAX_EVENTS = 300
MAX_VIEWERS = 100
KEEP = timedelta(hours=24)
"""Lo mismo que dura una llamada en Redis."""
HEARTBEAT_SECONDS = 15.0
CHARS_PER_SECOND = 14.0
"""Twilio no avisa cuándo termina de sonar una frase: se calcula, como en el director."""

SIMULATED: Final = "CAsimulado"
"""Así empiezan las llamadas del simulador. Un CallSid de Twilio solo lleva hexadecimales."""

_SHOWN = {"order_number", "report_number", "start", "end", "arrival", "delivery", "connected"}
"""De lo que devuelve una herramienta. El resto puede traer la cuenta o la dirección."""
_IDENTIFIERS = {"order_number", "report_number"}
_OPEN_EVENT_DATA = {
    "tool", "status", "verified", "retry_count", "role", "model", "first_token_ms",
    "from_role", "to", "approved", "language", "confidence",
}  # fmt: skip
"""Lo que ve cualquiera. El motivo de un traspaso o el peligro concreto (como `self_harm`), no."""


class Member(BaseModel):
    role: Role
    name: str


class Situation(BaseModel):
    id: str
    label: str
    required_actions: list[str]


class Turn(BaseModel):
    speaker: str
    role: Role | None
    at: datetime | None
    seconds: float
    interrupted: bool
    text: str | None


class Field(BaseModel):
    name: str
    confirmed: bool
    source: str
    value: Scalar | None


class Action(BaseModel):
    tool: str
    status: ToolStatus
    verified: bool
    requested_by: Role
    updated_at: datetime
    data: dict[str, JsonValue]


class Move(BaseModel):
    from_role: Role
    to: HandoffTarget
    approved: bool
    at: datetime


class Event(BaseModel):
    at: datetime
    layer: Layer
    kind: str
    latency_ms: int | None
    data: dict[str, JsonValue]


class CallView(BaseModel):
    """Una llamada, como la recibe el panel. Su gemelo en TypeScript: apps/dashboard/lib/types.ts"""

    id: UUID
    sector: str
    simulated: bool
    private: bool
    """Verdadero si trae lo que se dijo: solo con la llave del panel."""
    started_at: datetime
    ended_at: datetime | None
    language: Language
    urgency: Urgency | None
    emergency: bool
    danger: str | None
    status: TaskStatus
    verified: bool
    active: Role
    voice_reason: str
    pace: Pace
    cast: list[Member]
    situation: Situation | None
    turns: list[Turn]
    fields: list[Field]
    actions: list[Action]
    handoffs: list[Move]
    events: list[Event]


class _Call:
    def __init__(self, pack: Pack) -> None:
        self.pack = pack
        self.state: CallState | None = None
        self.results: dict[str, dict[str, JsonValue]] = {}
        self.events: list[KoroEvent] = []
        self.status: TaskStatus | None = None
        self.ended_at: datetime | None = None
        self.changed_at = datetime.now(UTC)


class Panel:
    """Las llamadas recientes de este servidor, en memoria: al reiniciar empieza vacío."""

    def __init__(self, key: str | None, *, trusted: bool = False) -> None:
        """`trusted`: el servidor solo escucha en esta máquina, así que no hace falta la llave."""
        self._key, self._trusted = key, trusted
        self._calls: dict[UUID, _Call] = {}
        self._viewers: set[_Viewer] = set()
        self.router = APIRouter()
        self.router.add_api_route("/panel/calls", self._stream, methods=["GET"])

    def follow(self, pack: Pack, calls: CallStore, ledger: Ledger) -> "Followed":
        return Followed(self, pack, calls, ledger)

    def views(self, *, private: bool) -> list[CallView]:
        return [view(call, private=private) for call in self._recent().values() if call.state]

    def _update(self, case_id: UUID, pack: Pack, change: Callable[[_Call], None]) -> None:
        call = self._calls.pop(case_id, None) or _Call(pack)
        change(call)
        call.changed_at = datetime.now(UTC)
        self._calls[case_id] = call  # Al final: la que cambió hace más tiempo sale primero.
        while len(self._calls) > MAX_CALLS:
            ended = (key for key, item in self._calls.items() if item.ended_at)
            del self._calls[next(ended, next(iter(self._calls)))]
        for viewer in self._viewers:
            viewer.mark(case_id)

    def _recent(self) -> dict[UUID, _Call]:
        oldest = datetime.now(UTC) - KEEP
        for case_id in [key for key, call in self._calls.items() if call.changed_at < oldest]:
            del self._calls[case_id]
        return self._calls

    def _private(self, request: Request) -> bool:
        scheme, _, given = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not given:
            return self._trusted
        if self._key and hmac.compare_digest(given.encode(), self._key.encode()):
            return True
        if self._trusted:
            return True
        raise HTTPException(401)

    async def _stream(self, request: Request) -> StreamingResponse:
        private = self._private(request)
        if len(self._viewers) >= MAX_VIEWERS:
            raise HTTPException(503)
        return StreamingResponse(
            self._watch(private=private),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    async def changes(self) -> AsyncGenerator[list[UUID]]:
        """Las llamadas que cambiaron desde la vez anterior, empezando por todas."""
        viewer = _Viewer(self._recent())
        self._viewers.add(viewer)
        try:
            while True:
                yield await viewer.next()
        finally:
            self._viewers.discard(viewer)

    async def _watch(self, *, private: bool) -> AsyncIterator[str]:
        yield ": hola\n\n"
        async with aclosing(self.changes()) as changes:
            async for changed in changes:
                for case_id in changed:
                    call = self._recent().get(case_id)
                    if call and call.state:
                        body = view(call, private=private).model_dump_json()
                        yield f"event: call\ndata: {body}\n\n"
                yield ": sigo\n\n"


class _Viewer:
    """Qué llamadas le falta ver. Si va lento, varios cambios le llegan como uno."""

    def __init__(self, calls: Mapping[UUID, _Call]) -> None:
        self._waiting = dict.fromkeys(calls)
        self._ready = asyncio.Event()
        if calls:
            self._ready.set()

    def mark(self, case_id: UUID) -> None:
        self._waiting[case_id] = None
        self._ready.set()

    async def next(self) -> list[UUID]:
        """Vacío si no hubo cambios en un rato: basta para que la conexión no se corte."""
        try:
            async with asyncio.timeout(HEARTBEAT_SECONDS):
                await self._ready.wait()
        except TimeoutError:
            return []
        waiting, self._waiting = list(self._waiting), {}
        self._ready.clear()
        return waiting


class Followed:
    """El `CallStore` de una llamada, que además avisa al panel. El director no se entera."""

    def __init__(self, panel: Panel, pack: Pack, calls: CallStore, ledger: Ledger) -> None:
        self._panel, self._pack = panel, pack
        self._calls, self._ledger = calls, ledger

    async def get(self, case_id: UUID) -> CallState | None:
        return await self._calls.get(case_id)

    async def put(self, state: CallState) -> None:
        await self._calls.put(state)  # Primero: que el panel falle no puede impedir guardar.
        await self._show(state)

    async def change(self, case_id: UUID, change: Change) -> CallState:
        state = await self._calls.change(case_id, change)
        await self._show(state)
        return state

    def event(self, event: KoroEvent) -> None:
        def change(call: _Call) -> None:
            call.events = [*call.events, event][-MAX_EVENTS:]
            if event.kind == "call_ended":
                call.ended_at = event.ts
                call.status = _final_status(event.payload.get("status"))
            elif event.kind == "call_resumed":
                call.ended_at = call.status = None

        self._panel._update(event.case_id, self._pack, change)

    async def _show(self, state: CallState) -> None:
        entries = await self._ledger.entries(state.case.case_id)
        results = {entry.key: entry.result.data for entry in entries}

        def change(call: _Call) -> None:
            call.state, call.results = state, results

        self._panel._update(state.case.case_id, self._pack, change)


def view(call: _Call, *, private: bool) -> CallView:
    assert call.state
    case = call.state.case
    leaf = find_leaf(call.pack, case)
    emergency = case.effective_urgency == "emergency"
    contact = case.contacts[0] if case.contacts else None
    first_event = call.events[0].ts if call.events else call.changed_at
    return CallView(
        id=case.case_id,
        sector=case.pack_id,
        simulated=bool(contact and (contact.provider_sid or "").startswith(SIMULATED)),
        private=private,
        started_at=contact.started_at if contact else first_event,
        ended_at=call.ended_at,
        language=case.language,
        urgency=case.effective_urgency,
        emergency=case.safety_flag is not None,
        danger=case.safety_flag.trigger_id if private and case.safety_flag else None,
        status=call.status or case.task_status,
        verified=case.verified,
        active=case.active_specialist,
        voice_reason=case.voice.reason,
        pace=case.voice.pace,
        cast=[
            Member(role=item.role, name=item.display_name)
            for item in call.pack.manifest.specialists
        ],
        situation=Situation(id=leaf.id, label=leaf.label, required_actions=leaf.required_actions)
        if leaf and (private or not emergency)
        else None,
        turns=[
            Turn(
                speaker=turn.speaker,
                role=turn.role,
                at=turn.at,
                seconds=round(len(turn.text) / CHARS_PER_SECOND, 1),
                interrupted=turn.interrupted,
                text=turn.text if private else None,
            )
            for turn in call.state.turns
        ],
        fields=[
            Field(
                name=name,
                confirmed=item.confirmed,
                source=item.source,
                value=item.value if private else None,
            )
            for name, item in case.fields.items()
        ],
        actions=[
            Action(
                tool=action.tool,
                status=action.status,
                verified=action.verified,
                requested_by=action.requested_by,
                updated_at=action.updated_at,
                data={
                    name: value
                    for name, value in call.results.get(action.idempotency_key, {}).items()
                    if name in _SHOWN and (private or name not in _IDENTIFIERS)
                },
            )
            for action in case.actions
        ],
        handoffs=[
            Move(from_role=move.from_role, to=move.to, approved=move.approved, at=move.at)
            for move in case.handoffs
        ],
        events=[
            Event(
                at=event.ts,
                layer=event.layer,
                kind=event.kind,
                latency_ms=event.latency_ms,
                data={
                    name: value
                    for name, value in event.payload.items()
                    if private or name in _OPEN_EVENT_DATA
                },
            )
            for event in call.events
        ],
    )


def _final_status(value: JsonValue | None) -> TaskStatus | None:
    match value:
        case "verified_done" | "handed_to_human" | "abandoned" | "open":
            return value
        case _:
            return None
