"""Cuánto tarda nuestro código con muchas llamadas a la vez, sin Claude ni Twilio.

uv run python bench/voice/load.py --calls 20

El modelo contesta al instante: lo medido es servidor, director, clasificador y red local. La meta
del README es un p95 de 50 ms. Con `KORO_EMBEDDER` mide el clasificador real; sin él, el básico.
"""

import argparse
import asyncio
import logging
import statistics
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace

from koro.relay_sim import ScriptedBrain
from koro.relay_sim.demo import CALLER, LAST_WORDS, REPLIES
from koro.relay_sim.phone import call
from koro.relay_sim.server import local_server
from koro.runtime import Services
from koro.runtime.services import open_services

GOAL_MS = 50


@asynccontextmanager
async def scripted() -> AsyncIterator[Services]:
    async with open_services("buildings", brain=ScriptedBrain([])) as found:
        yield replace(found, new_brain=lambda: ScriptedBrain(REPLIES))


async def one_call(url: str, wait: float) -> list[int]:
    """Lo que tardó cada respuesta a algo dicho. El PIN no cuenta: espera a la herramienta."""
    await asyncio.sleep(wait)
    found: list[int] = []
    async with call(url) as phone:
        spoke = False
        for cue, answer in [*CALLER, (LAST_WORDS, "")]:
            heard = await phone.wait_for(cue, timeout=90)
            if spoke and heard.answered_ms is not None:
                found.append(heard.answered_ms)
            spoke = bool(answer) and not answer.startswith("#")
            if answer:
                await (phone.press(answer[1:] + "#") if not spoke else phone.say(answer))
    return found


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--calls", type=int, default=20)
    calls: int = parser.parse_args().calls
    logging.getLogger("koro").setLevel(logging.ERROR)
    async with local_server(scripted) as url:
        runs = await asyncio.gather(*(one_call(url, i * 0.05) for i in range(calls)))
    times = sorted(ms for run in runs for ms in run)
    p95 = statistics.quantiles(times, n=20)[-1]
    print(f"{calls} llamadas a la vez, {len(times)} respuestas")
    print(f"Mediana {statistics.median(times):.0f} ms, p95 {p95:.0f} ms, peor {times[-1]} ms")
    print(f"Meta de p95: {GOAL_MS} ms. {'Se cumple' if p95 <= GOAL_MS else 'No se cumple'} aquí.")


if __name__ == "__main__":
    asyncio.run(main())
