"""Haiku contra Sonnet en los mismos turnos: cuánto tardan, qué aciertan y cuánto cuestan.

uv run --env-file .env python bench/voice/models.py            # unas 30 llamadas, con tope
uv run python bench/voice/models.py --dry-run                  # cuenta las llamadas; no gasta

Usa las situaciones y la revisión de bench/text/specialists.py. Es una muestra corta: sirve para
comparar tiempos, no para dar por buena la calidad.
"""

import argparse
import asyncio
import importlib.util
import os
import statistics
import sys
from pathlib import Path
from typing import Any

import httpx2
from anthropic import AsyncAnthropic, DefaultAsyncHttpxClient

from koro.packs import PACKS_DIR
from koro.runtime.services import models
from koro.specialists import Settings, SpecialistEngine
from koro.specialists.engine import Tier

CHOSEN = (
    "saludo con fuga",
    "verificado, pasa a Despacho",
    "anota datos",
    "crea la orden",
    "pide hora sin respuesta del técnico",
    "gas de pasada",
)
PRICES = {"claude-haiku-5-5": (0.10, 0.50, 0.01), "claude-sonnet-5-6": (2.0, 10.0, 0.10)}
TIERS: tuple[Tier, ...] = ("fast", "capable")
MAX_CALLS = 40


class Budget:
    """Cuenta las peticiones que salen de verdad, también las de respaldo, y corta en el tope."""

    def __init__(self, limit: int) -> None:
        self.limit, self.used = limit, 0

    async def spend(self, _: httpx2.Request) -> None:
        if self.used >= self.limit:
            raise httpx2.ConnectError("tope de llamadas")
        self.used += 1


def situations() -> Any:
    path = Path(__file__).parents[1] / "text" / "specialists.py"
    spec = importlib.util.spec_from_file_location("specialists_bench", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    module.PRICES.update(PRICES)
    return module


async def compare(client: AsyncAnthropic, budget: Budget, repeat: int) -> None:
    bench = situations()
    cases = [case for case in bench.CASES if case.name in CHOSEN]
    # Sin respaldo por tiempo: aquí se mide cada modelo solo.
    settings = Settings(
        models=models(os.environ).models,
        backup_after={"fast": 60, "capable": 60},
        give_up_after=30,
    )
    engine = SpecialistEngine(bench.PACK, PACKS_DIR / "buildings", client, settings)
    total = 0.0
    for tier in TIERS:
        name = settings.models[tier]
        for role in sorted({case.role for case in cases}):
            await engine.warm(role, tier)
        runs = []
        print(f"\n## {name}\n")
        for case in cases:
            for _ in range(repeat):
                if budget.used >= budget.limit:
                    print(f"Se llegó al tope de {budget.limit} llamadas.")
                    break
                result = await bench.run(engine, case, tier)
                runs.append(result)
                mark = "; ".join(result.wrong) or "bien"
                print(f"{result.first_sentence or '-':>5} ms  {case.name}: {mark}")
        total += (cost := sum(item.cost for item in runs))
        first = [item.first_sentence for item in runs if item.first_sentence]
        if first:
            print(
                f"\nPrimera frase: mediana {statistics.median(first):.0f} ms, "
                f"peor {max(first)} ms, {len(first)} turnos"
            )
        good = sum(not item.wrong for item in runs)
        print(f"Correctos: {good}/{len(runs)}. Costo: USD {cost:.4f}")
    print(f"\n{budget.used} llamadas. Costo total aproximado: USD {total:.4f}, sin el arranque.")


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeat", type=int, default=2)
    parser.add_argument("--max-calls", type=int, default=MAX_CALLS)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    bench = situations()
    cases = [case for case in bench.CASES if case.name in CHOSEN]
    planned = len(TIERS) * (len(cases) * args.repeat + len({case.role for case in cases}))
    print(f"{planned} llamadas previstas, máximo {args.max_calls}.")
    if args.dry_run:
        return
    if not os.environ.get("ANTHROPIC_API_KEY"):
        sys.exit("Falta ANTHROPIC_API_KEY en .env.")
    budget = Budget(args.max_calls)
    http = DefaultAsyncHttpxClient(event_hooks={"request": [budget.spend]})
    async with AsyncAnthropic(http_client=http) as client:
        await compare(client, budget, args.repeat)


if __name__ == "__main__":
    asyncio.run(main())
