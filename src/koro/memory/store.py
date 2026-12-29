"""Dónde vive una llamada en curso: Redis, para sobrevivir a un redespliegue. RNF-07."""

from collections.abc import Callable
from typing import Protocol
from uuid import UUID

from pydantic import Field
from redis.asyncio import Redis
from redis.exceptions import WatchError

from koro.contracts import CaseFile, Utterance
from koro.contracts.common import Contract, Slug

KEEP_SECONDS = 24 * 60 * 60
TRIES = 10


class CallState(Contract):
    case: CaseFile
    step: Slug
    turns: list[Utterance] = Field(default_factory=list)
    summary: str = ""
    """Lo que ya no cabe en `turns`, sin pasar por un modelo."""
    history: str = ""
    """De llamadas anteriores. Solo se usa tras el PIN."""


type Change = Callable[[CallState], CallState]


class CallStore(Protocol):
    async def get(self, case_id: UUID) -> CallState | None: ...

    async def put(self, state: CallState) -> None: ...

    async def change(self, case_id: UUID, change: Change) -> CallState:
        """Leer, cambiar y guardar sin pisar lo que otra capa escribió entre medio."""
        ...


class LocalStore:
    """Para pruebas y simulador: se pierde al reiniciar."""

    def __init__(self) -> None:
        self._calls: dict[UUID, CallState] = {}

    async def get(self, case_id: UUID) -> CallState | None:
        return self._calls.get(case_id)

    async def put(self, state: CallState) -> None:
        self._calls[state.case.case_id] = state

    async def change(self, case_id: UUID, change: Change) -> CallState:
        if case_id not in self._calls:
            raise LookupError(f"no hay llamada {case_id}")
        self._calls[case_id] = change(self._calls[case_id])
        return self._calls[case_id]


class RedisStore:
    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    async def get(self, case_id: UUID) -> CallState | None:
        raw = await self._redis.get(_name(case_id))
        return CallState.model_validate_json(raw) if raw else None

    async def put(self, state: CallState) -> None:
        name = _name(state.case.case_id)
        await self._redis.set(name, state.model_dump_json(), ex=KEEP_SECONDS)

    async def change(self, case_id: UUID, change: Change) -> CallState:
        name = _name(case_id)
        async with self._redis.pipeline(transaction=True) as pipe:
            for _ in range(TRIES):
                await pipe.watch(name)
                raw = await pipe.get(name)
                if raw is None:
                    raise LookupError(f"no hay llamada {case_id}")
                state = change(CallState.model_validate_json(raw))
                pipe.multi()  # type: ignore[no-untyped-call]
                pipe.set(name, state.model_dump_json(), ex=KEEP_SECONDS)
                try:
                    await pipe.execute()
                except WatchError:
                    continue
                return state
        raise TimeoutError(f"demasiados cambios a la vez en {case_id}")


def _name(case_id: UUID) -> str:
    return f"koro:call:{case_id}"
