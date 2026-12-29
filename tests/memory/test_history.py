"""Memoria entre llamadas, contra Postgres con pgvector de verdad. RF-17.

Se salta sin KORO_TEST_DATABASE_URL. En CI siempre corre. Borra lo que haya en esas tablas.
"""

import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import asyncpg
import numpy as np
import pytest
from test_call import case

from koro.contracts.case import VoiceChoice
from koro.memory import CallerHistory, Example, ExampleLibrary, add_examples, prepare

URL = os.environ.get("KORO_TEST_DATABASE_URL")
pytestmark = [pytest.mark.anyio, pytest.mark.skipif(not URL, reason="sin Postgres de prueba")]
AT = datetime(2027, 1, 5, tzinfo=UTC)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
async def db() -> AsyncIterator[asyncpg.Pool]:
    async with asyncpg.create_pool(URL, min_size=1, max_size=2) as pool:
        await prepare(pool)
        await prepare(pool)  # Repetirlo no rompe nada.
        await pool.execute("truncate caller, past_case, turn_example")
        yield pool


async def test_the_next_call_remembers(db: asyncpg.Pool) -> None:
    history = CallerHistory(db)
    assert await history.recall("caller_4b", "buildings") is None
    slow = VoiceChoice(voice_id="grave", pace="slow", reason="lo pidió")
    file = case(voice=slow, language="en")
    await history.remember(file, ["E-1042"], AT)
    await history.remember(file.model_copy(update={"task_status": "abandoned"}), ["E-1042"], AT)

    known = await history.recall("caller_4b", "buildings")
    assert known
    assert (known.language, known.voice_id, known.pace) == ("en", "grave", "slow")
    assert len(known.cases) == 1
    assert "ceiling_leak" in known.for_the_model()
    assert "E-1042" in known.for_the_model()
    assert "se cortó" in known.for_the_model()


async def test_it_shows_the_latest_cases_of_this_pack(db: asyncpg.Pool) -> None:
    history = CallerHistory(db)
    for days in range(5):
        await history.remember(case(), [f"E-{days}"], AT + timedelta(days=days))
    await history.remember(case(pack_id="workshop"), ["T-1"], AT + timedelta(days=9))
    known = await history.recall("caller_4b", "buildings")
    assert known
    assert [item.order_numbers for item in known.cases] == [["E-4"], ["E-3"], ["E-2"]]


async def test_forgetting_removes_everything(db: asyncpg.Pool) -> None:
    history = CallerHistory(db)
    await history.remember(case(), [], AT)
    assert await history.forget("caller_4b")
    assert not await history.forget("caller_4b")
    assert await db.fetchval("select count(*) from past_case") == 0


async def test_the_library_picks_the_closest_approved_example(db: asyncpg.Pool) -> None:
    def example(said: str, reply: str) -> Example:
        return Example(
            id=uuid4(),
            pack_id="buildings",
            role="dispatch",
            language="es",
            leaf="ceiling_leak",
            said=said,
            reply=reply,
        )

    axes = np.eye(384)
    known = [example("gotea", "Voy a ayudarte."), example("no abre", "Entiendo.")]
    await add_examples(db, known, axes[:2], approved=True)
    await add_examples(db, [example("gotea mucho", "Sin aprobar.")], axes[:1])

    library = await ExampleLibrary.load(db, "buildings")
    assert len(library.examples) == 2
    near = axes[:1] * 0.9 + axes[1:2] * 0.1
    picked = library.pick(near, "dispatch", "es", "ceiling_leak")
    assert [item.text for item in picked] == ["gotea", "Voy a ayudarte."]
    assert library.pick(near, "dispatch", "en", "ceiling_leak") == []
    assert library.pick(near, "dispatch", "es", "lockout") == []
    assert library.pick(axes[5:6], "dispatch", "es", "ceiling_leak") == []
    assert (await ExampleLibrary.load(db, "workshop")).pick(near, "dispatch", "es", None) == []
