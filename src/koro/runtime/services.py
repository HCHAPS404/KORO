"""Arma lo que necesita el servidor a partir de las variables de entorno."""

import logging
import os
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from pathlib import Path

from anthropic import AsyncAnthropic
from redis.asyncio import Redis

from koro.contracts import Pack
from koro.contracts.common import Role
from koro.director import Brain, EarlyBrain, Understanding
from koro.director import Settings as DirectorSettings
from koro.guard import Guard, GuardedTurns
from koro.mcp_mocks import Script, World, connect, load_seed
from koro.memory import CallStore, LocalStore, RedisStore
from koro.packs import PACKS_DIR, load_pack
from koro.specialists import EarlyTurn, SpecialistEngine
from koro.specialists.engine import DEFAULTS, Settings, Tier
from koro.tools import Ledger, MemoryLedger, RedisLedger
from koro.understanding import (
    CLASSIFIER_FILE,
    Classifier,
    Reader,
    char_ngrams,
    load_examples,
    reading_notes,
)

from .app import Services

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


def load_classifier(pack: Pack, folder: Path, model: str | None) -> Classifier:
    """Con la carpeta del modelo, los pesos ya entrenados. Sin ella, la base sin modelo."""
    if model:
        from koro.understanding.onnx import OnnxEmbedder

        return Classifier.load(pack, folder / CLASSIFIER_FILE, OnnxEmbedder(Path(model)))
    log.warning("sin KORO_EMBEDDER: se entrena el clasificador básico, solo para desarrollo")
    return Classifier.train(pack, load_examples(folder, pack), char_ngrams)


def pack_folder(pack_id: str) -> Path:
    known = sorted(path.parent.name for path in PACKS_DIR.glob("*/pack.yaml"))
    if pack_id not in known:
        raise ValueError(f"no existe el paquete {pack_id}; hay {', '.join(known)}")
    return PACKS_DIR / pack_id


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
    """Sin `pack_id` usa el sector de `KORO_PACK`. `brain` reemplaza a Claude en el simulador y en
    las pruebas.
    """
    folder = pack_folder(pack_id or env.get("KORO_PACK") or "buildings")
    pack = load_pack(folder)
    levels = tiers(env, pack)
    if brain:
        scripted = brain

        def new_brain() -> Brain:
            return scripted
    else:
        client = client or AsyncAnthropic()
        engine = SpecialistEngine(pack, folder, client, models(env))
        await engine.warm("reception", levels.get("reception", "fast"))
        reader = Reader(pack, client, reading_notes(folder))
        guarded = GuardedTurns(engine, Guard(pack, folder), reader=reader)

        def new_brain() -> Brain:
            return EarlyBrain(guarded, EarlyTurn(engine), ahead=env.get("KORO_EARLY") != "0")

    redis = Redis.from_url(env["REDIS_URL"]) if env.get("REDIS_URL") else None
    ledger: Ledger = RedisLedger(redis) if redis else MemoryLedger()
    calls: CallStore = RedisStore(redis) if redis else LocalStore()
    try:
        async with connect(World(load_seed(folder), script)) as servers:
            yield Services(
                pack=pack,
                folder=folder,
                new_brain=new_brain,
                understanding=understanding
                or load_classifier(pack, folder, env.get("KORO_EMBEDDER")),
                servers=servers,
                ledger=ledger,
                calls=calls,
                settings=DirectorSettings(tiers=levels),
            )
    finally:
        if redis:
            await redis.aclose()
