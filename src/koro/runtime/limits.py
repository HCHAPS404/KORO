"""Cuántas llamadas se atienden. El número público lo puede marcar cualquiera, y cada una cuesta."""

import logging
from datetime import datetime
from typing import Protocol

from redis.asyncio import Redis

log = logging.getLogger(__name__)

KEEP_SECONDS = 2 * 24 * 60 * 60
HIDDEN = {"", "anonymous", "+266696687", "+86282452253", "+464"}
"""Así llega un número oculto. Es el mismo para todos: no se puede contar como una persona."""
HIDDEN_SHARE = 4
"""Entre todos los ocultos, cuántas veces el tope de un número."""


class CallCounter(Protocol):
    async def add(self, name: str) -> int:
        """Suma una y devuelve cuántas van."""
        ...


class LocalCounter:
    """Para pruebas y simulador: se pierde al reiniciar."""

    def __init__(self) -> None:
        self._counts: dict[str, int] = {}

    async def add(self, name: str) -> int:
        self._counts[name] = self._counts.get(name, 0) + 1
        return self._counts[name]


class RedisCounter:
    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    async def add(self, name: str) -> int:
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.incr(f"koro:calls:{name}")
            pipe.expire(f"koro:calls:{name}", KEEP_SECONDS)
            count, _ = await pipe.execute()
        return int(count)


async def too_many(
    counter: CallCounter, sender: str, caller_id: str, today: datetime, each: int, total: int
) -> bool:
    """Suma esta llamada. Con 0 no hay tope. Si no se puede contar, se atiende."""
    hidden = sender.strip().lower() in HIDDEN
    who, limit = ("hidden", each * HIDDEN_SHARE) if hidden else (caller_id, each)
    day = f"{today:%Y%m%d}"
    try:
        # El rechazado por su propio tope no gasta el cupo de los demás.
        if limit and await counter.add(f"{day}:{who}") > limit:
            return True
        return bool(total) and await counter.add(f"{day}:total") > total
    except Exception as error:
        log.warning("no se pudo contar la llamada: %s", type(error).__name__)
        return False
