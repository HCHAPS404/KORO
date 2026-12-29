"""Lo que la puerta ya hizo en cada caso. Aquí viven la idempotencia y los números de orden."""

from collections.abc import Iterable
from typing import Protocol
from uuid import UUID

from redis.asyncio import Redis

from koro.contracts import ToolResult
from koro.contracts.common import Contract, NonEmpty, Role, Slug, Timestamp

KEEP_SECONDS = 24 * 60 * 60


class Entry(Contract):
    key: NonEmpty
    tool: Slug
    requested_by: Role
    fingerprint: str
    """Resumen de los datos enviados. Vacío si llevaban un secreto, como el PIN."""
    result: ToolResult
    updated_at: Timestamp


class Ledger(Protocol):
    async def entries(self, case_id: UUID) -> list[Entry]:
        """De la más antigua a la más reciente."""
        ...

    async def put(self, case_id: UUID, entry: Entry) -> None: ...


class MemoryLedger:
    """Para pruebas y simulador: se pierde al reiniciar."""

    def __init__(self) -> None:
        self._cases: dict[UUID, dict[str, Entry]] = {}

    async def entries(self, case_id: UUID) -> list[Entry]:
        return _by_time(self._cases.get(case_id, {}).values())

    async def put(self, case_id: UUID, entry: Entry) -> None:
        self._cases.setdefault(case_id, {})[entry.key] = entry


class RedisLedger:
    """Sobrevive a un redespliegue en mitad de la llamada."""

    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    async def entries(self, case_id: UUID) -> list[Entry]:
        # Redis no guarda el orden de un hash.
        found = await self._redis.hvals(_name(case_id))
        return _by_time(Entry.model_validate_json(raw) for raw in found)

    async def put(self, case_id: UUID, entry: Entry) -> None:
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.hset(_name(case_id), entry.key, entry.model_dump_json())
            pipe.expire(_name(case_id), KEEP_SECONDS)
            await pipe.execute()


def _by_time(entries: Iterable[Entry]) -> list[Entry]:
    return sorted(entries, key=lambda entry: entry.updated_at)


def _name(case_id: UUID) -> str:
    return f"koro:tools:{case_id}"
