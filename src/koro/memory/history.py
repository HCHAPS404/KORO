"""Lo que se recuerda de quien llama entre una llamada y otra. RF-17.

Se lee al contestar y se escribe al colgar: nunca dentro de un turno.
"""

from datetime import datetime
from pathlib import Path
from uuid import UUID

import asyncpg
from pydantic import Field

from koro.contracts import CaseFile
from koro.contracts.common import Contract, Language, NonEmpty, Pace, Slug, Timestamp

SCHEMA = Path(__file__).with_name("schema.sql")
SHOWN = 3


class PastCase(Contract):
    case_id: UUID
    leaf: Slug | None
    task_status: str
    order_numbers: list[str]
    closed_at: Timestamp


class Remembered(Contract):
    """Idioma y voz se usan desde el saludo. Los casos, solo tras el PIN."""

    language: Language
    voice_id: NonEmpty | None = None
    pace: Pace | None = None
    cases: list[PastCase] = Field(default_factory=list)

    def for_the_model(self) -> str:
        """Texto para `CallMemory.open(history=…)`."""
        states = {
            "open": "quedó abierto",
            "verified_done": "quedó resuelto",
            "handed_to_human": "lo tomó una persona",
            "abandoned": "se cortó antes de terminar",
        }
        lines = [
            f"- {case.leaf or 'sin situación clara'}, {case.closed_at:%Y-%m-%d}: "
            + states.get(case.task_status, case.task_status)
            + (f", orden {', '.join(case.order_numbers)}" if case.order_numbers else "")
            for case in self.cases
        ]
        return "\n".join(["Llamadas anteriores de esta persona:", *lines]) if lines else ""


async def prepare(db: asyncpg.Pool) -> None:
    """Crea las tablas que falten. Se puede correr cada vez que arranca el servidor."""
    await db.execute(SCHEMA.read_text(encoding="utf-8"))


class CallerHistory:
    def __init__(self, db: asyncpg.Pool) -> None:
        self._db = db

    async def recall(self, caller_id: str, pack_id: str) -> Remembered | None:
        caller = await self._db.fetchrow(
            "select language, voice_id, pace from caller where caller_id = $1", caller_id
        )
        if caller is None:
            return None
        cases = await self._db.fetch(
            "select case_id, leaf, task_status, order_numbers, closed_at from past_case"
            " where caller_id = $1 and pack_id = $2 order by closed_at desc limit $3",
            caller_id,
            pack_id,
            SHOWN,
        )
        return Remembered.model_validate(
            dict(caller) | {"cases": [PastCase.model_validate(dict(row)) for row in cases]}
        )

    async def remember(self, case: CaseFile, order_numbers: list[str], at: datetime) -> None:
        """Al colgar. Repetirlo con el mismo caso lo actualiza, no lo duplica."""
        async with self._db.acquire() as db, db.transaction():
            await db.execute(
                "insert into caller (caller_id, language, voice_id, pace) values ($1, $2, $3, $4)"
                " on conflict (caller_id) do update set language = $2, voice_id = $3, pace = $4,"
                " updated_at = now()",
                case.caller.caller_id,
                case.language,
                case.voice.voice_id,
                case.voice.pace,
            )
            await db.execute(
                "insert into past_case (case_id, caller_id, pack_id, leaf, task_status,"
                " order_numbers, closed_at) values ($1, $2, $3, $4, $5, $6, $7)"
                " on conflict (case_id) do update set leaf = $4, task_status = $5,"
                " order_numbers = $6, closed_at = $7",
                case.case_id,
                case.caller.caller_id,
                case.pack_id,
                case.branch.subtype if case.branch else None,
                case.task_status,
                order_numbers,
                at,
            )

    async def forget(self, caller_id: str) -> bool:
        """Borra a una persona y todos sus casos."""
        done = await self._db.execute("delete from caller where caller_id = $1", caller_id)
        return done != "DELETE 0"
