"""Arma lo que necesita el servidor a partir de las variables de entorno."""

import asyncio
import logging
import os
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import replace
from pathlib import Path

import asyncpg
from anthropic import AsyncAnthropic
from redis.asyncio import Redis

from koro.contracts import Pack
from koro.contracts.common import Role
from koro.director import Brain, EarlyBrain, Understanding
from koro.director import Settings as DirectorSettings
from koro.guard import Guard, GuardedTurns
from koro.mcp_mocks import Script, World, connect, load_seed
from koro.memory import CallerHistory, CallStore, LocalStore, RedisStore, prepare
from koro.packs import PACKS_DIR, load_pack
from koro.specialists import EarlyTurn, SpecialistEngine
from koro.specialists.engine import DEFAULTS, Settings, Tier
from koro.tools import Ledger, MemoryLedger, RedisLedger
from koro.understanding import (
    CLASSIFIER_FILE,
    Classifier,
    Embedder,
    Reader,
    char_ngrams,
    load_examples,
    reading_notes,
)

from .app import Services
from .limits import CallCounter, LocalCounter, RedisCounter

log = logging.getLogger(__name__)

CAPABLE = "claude-sonnet-5-6"
"""El equipo acordó Sonnet; `DEFAULTS` de los especialistas todavía dice Opus."""

WAITING_AFTER = 1.0
"""A los 0,65 s la frase de espera sonaba en casi todos los turnos: Haiku con la guardia tarda
cerca de un segundo en tener su primera frase."""


def models(env: Mapping[str, str]) -> Settings:
    """`KORO_MODEL_CAPABLE` cambia el modelo capaz. El rápido no: el motor le apaga el
    pensamiento, y Sonnet y Opus lo rechazan. Para eso está `KORO_CAPABLE_ROLES`.
    """
    names: dict[Tier, str] = {
        "fast": DEFAULTS.models["fast"],
        "capable": env.get("KORO_MODEL_CAPABLE") or CAPABLE,
    }
    return Settings(models=names, waiting_after=WAITING_AFTER)


def tiers(env: Mapping[str, str], pack: Pack) -> dict[Role, Tier]:
    """`KORO_CAPABLE_ROLES=reception,dispatch` pasa esos especialistas al modelo capaz."""
    wanted = {name.strip() for name in env.get("KORO_CAPABLE_ROLES", "").split(",")} - {""}
    roles = {item.role for item in pack.manifest.specialists if item.role != "safety"}
    if unknown := wanted - roles:
        raise ValueError(f"KORO_CAPABLE_ROLES: no existe {', '.join(sorted(unknown))}")
    return {role: "capable" for role in roles if role in wanted}


def load_classifier(
    pack: Pack, folder: Path, model: str | None, embedder: Embedder | None = None
) -> Classifier:
    """Con la carpeta del modelo, los pesos ya entrenados. Sin ella, la base sin modelo."""
    embedder = embedder or load_embedder(model)
    if embedder:
        return Classifier.load(pack, folder / CLASSIFIER_FILE, embedder)
    log.warning("sin KORO_EMBEDDER: se entrena el clasificador básico, solo para desarrollo")
    return Classifier.train(pack, load_examples(folder, pack), char_ngrams)


def load_embedder(model: str | None) -> Embedder | None:
    if not model:
        return None
    from koro.understanding.onnx import OnnxEmbedder

    return OnnxEmbedder(Path(model))


def pack_folder(pack_id: str) -> Path:
    known = sorted(path.parent.name for path in PACKS_DIR.glob("*/pack.yaml"))
    if pack_id not in known:
        raise ValueError(f"no existe el paquete {pack_id}; hay {', '.join(known)}")
    return PACKS_DIR / pack_id


def dialed_packs(env: Mapping[str, str]) -> dict[str, str]:
    """Qué sector atiende cada número. Cada paquete dice en `number_env` sus variables."""
    found: dict[str, str] = {}
    for path in sorted(PACKS_DIR.glob("*/pack.yaml")):
        for name in load_pack(path.parent).manifest.number_env:
            if number := env.get(name, "").strip():
                if number in found:
                    raise ValueError(f"{name}: ese número ya es de {found[number]}")
                found[number] = path.parent.name
    return found


@asynccontextmanager
async def open_services(
    pack_id: str | None = None,
    *,
    brain: Brain | None = None,
    client: AsyncAnthropic | None = None,
    understanding: Understanding | None = None,
    script: Script | None = None,
    env: Mapping[str, str] = os.environ,
) -> AsyncIterator[Services]:
    """Sin `pack_id` abre el sector de `KORO_PACK` y, además, los que tengan número propio.
    `brain` reemplaza a Claude en el simulador y en las pruebas.
    """
    main = pack_id or env.get("KORO_PACK") or "buildings"
    pack_folder(main)
    numbers = {} if pack_id else dialed_packs(env)
    if brain is None:
        client = client or AsyncAnthropic()
    # Uno para todos los sectores: el modelo ocupa memoria.
    embedder = None if understanding else load_embedder(env.get("KORO_EMBEDDER"))

    async with AsyncExitStack() as stack:
        redis = Redis.from_url(env["REDIS_URL"]) if env.get("REDIS_URL") else None
        if redis:
            stack.push_async_callback(redis.aclose)
        ledger: Ledger = RedisLedger(redis) if redis else MemoryLedger()
        calls: CallStore = RedisStore(redis) if redis else LocalStore()
        counter: CallCounter = RedisCounter(redis) if redis else LocalCounter()
        history = await _open_history(stack, env.get("DATABASE_URL"))

        async def sector(name: str) -> Services:
            folder = pack_folder(name)
            pack = load_pack(folder)
            levels = tiers(env, pack)
            world = World(load_seed(folder), script)
            return Services(
                pack=pack,
                folder=folder,
                new_brain=await _brains(pack, folder, client, env, levels, brain),
                understanding=understanding or load_classifier(pack, folder, None, embedder),
                servers=await stack.enter_async_context(connect(world)),
                ledger=ledger,
                calls=calls,
                settings=DirectorSettings(tiers=levels),
                history=history,
                counter=counter,
            )

        opened = {name: await sector(name) for name in dict.fromkeys([main, *numbers.values()])}
        log.info("sectores: %s", ", ".join(opened))
        others = {number: opened[name] for number, name in numbers.items()}
        yield replace(opened[main], others=others)


async def _brains(
    pack: Pack,
    folder: Path,
    client: AsyncAnthropic | None,
    env: Mapping[str, str],
    levels: Mapping[Role, Tier],
    scripted: Brain | None,
) -> Callable[[], Brain]:
    if scripted:
        return lambda: scripted
    assert client
    engine = SpecialistEngine(pack, folder, client, models(env))
    await engine.warm("reception", levels.get("reception", "fast"))
    reader = Reader(pack, client, reading_notes(folder))
    guarded = GuardedTurns(engine, Guard(pack, folder), reader=reader)
    ahead = env.get("KORO_EARLY") != "0"
    return lambda: EarlyBrain(guarded, EarlyTurn(engine), ahead=ahead)


async def _open_history(
    stack: AsyncExitStack[bool | None], url: str | None
) -> CallerHistory | None:
    """Sin Postgres, o si no abre, KORO atiende igual: solo no recuerda llamadas anteriores."""
    if not url:
        return None
    pool = asyncpg.create_pool(url, min_size=1, max_size=5)
    try:
        async with asyncio.timeout(10):
            await pool
            await prepare(pool)
    except Exception as error:
        log.warning("sin historial de llamadas: %s", type(error).__name__)
        pool.terminate()
        return None
    stack.push_async_callback(pool.close)
    return CallerHistory(pool)
