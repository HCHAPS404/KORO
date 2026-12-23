"""Cuánto se gana pensando antes de que la persona termine de hablar, con Claude de verdad. RNF-01.

uv run --env-file .env python bench/voice/early.py

Hace la misma llamada dos veces, sin adelantar y adelantando, contra el servidor real y con la
guardia puesta. Las respuestas de quien llama son fijas. Corta en el tope de peticiones.
"""

import argparse
import asyncio
import json
import os
import statistics
import sys
from collections import Counter
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace

import httpx2
from anthropic import AsyncAnthropic, DefaultAsyncHttpxClient

from koro.contracts import KoroEvent
from koro.mcp_mocks import Script
from koro.relay_sim.phone import Phone, call
from koro.relay_sim.server import local_server
from koro.runtime import Services
from koro.runtime.services import open_services

CALLER = (
    "Hola, me está entrando agua por el techo del baño",
    "#2468#",
    "No, no hay enchufes ni lámparas cerca",
    "Sí, sigue cayendo agua",
    "Sí, pueden entrar a mi apartamento",
    "Sí, está bien",
)
PER_CALL = {"haiku": 0.0002, "sonnet": 0.0045}
"""USD por petición, con margen sobre lo medido en specs/specialists.md."""
QUIET = 2.5
"""Segundos sin que KORO hable para que conteste la persona."""


class Requests:
    """Cuenta las peticiones que salen, también borradores y lecturas, y corta en el tope."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.sent: Counter[str] = Counter()

    async def count(self, request: httpx2.Request) -> None:
        if self.sent.total() >= self.limit:
            raise httpx2.ConnectError("tope de peticiones")
        model = json.loads(request.content)["model"]
        self.sent[next((name for name in PER_CALL if name in model), "sonnet")] += 1

    @property
    def cost(self) -> float:
        return sum(PER_CALL[name] * count for name, count in self.sent.items())


async def listen(phone: Phone) -> int | None:
    """Todo lo que diga KORO hasta que se calle. Devuelve la espera de su primera frase."""
    waited: int | None = None
    timeout = 15.0
    while True:
        try:
            async with asyncio.timeout(timeout):
                heard = await phone.heard.get()
        except TimeoutError:
            return waited
        if heard is None:
            raise ConnectionError
        if waited is None:
            waited = heard.waited_ms
        print(f"  KORO: {heard.text}" + (f"  [{heard.waited_ms} ms]" if heard.waited_ms else ""))
        timeout = QUIET


async def one_call(early: bool, pause: float, requests: Requests) -> list[int]:
    blocked: list[str] = []

    def note(event: KoroEvent) -> None:
        if event.kind == "blocked":
            blocked.append(", ".join(str(item) for item in event.payload["reasons"]))  # type: ignore[union-attr]

    http = DefaultAsyncHttpxClient(event_hooks={"request": [requests.count]})
    async with AsyncAnthropic(http_client=http) as client:

        @asynccontextmanager
        async def services() -> AsyncIterator[Services]:
            env = {**os.environ, "KORO_EARLY": "1" if early else "0"}
            script = Script(technician_seconds=1, sms_seconds=0.5)
            async with open_services(client=client, script=script, env=env) as found:
                yield replace(found, emit=note)

        waits = []
        async with local_server(services) as url, call(url) as phone:
            try:
                await listen(phone)
                for line in CALLER:
                    print(f"  Persona: {line}")
                    if line.startswith("#"):
                        await phone.press(line[1:])
                        await listen(phone)
                        continue
                    await phone.say(line, pause)
                    if (waited := await listen(phone)) is not None:
                        waits.append(waited)
            except ConnectionError:
                print("  (KORO pasó la llamada a una persona)")
    print(f"  Frases que frenó la guardia: {'; '.join(blocked) or 'ninguna'}")
    return waits


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pause", type=float, default=0.6, help="lo que tarda Twilio en confirmar")
    parser.add_argument("--max-requests", type=int, default=150)
    args = parser.parse_args()
    if not os.environ.get("ANTHROPIC_API_KEY"):
        sys.exit("Falta ANTHROPIC_API_KEY en .env.")
    requests = Requests(args.max_requests)
    results = {}
    for name, early in (("Sin adelantar", False), ("Adelantando", True)):
        print(f"\n## {name}\n")
        results[name] = await one_call(early, args.pause, requests)
    print("\n## Resultado\n")
    for name, waits in results.items():
        if waits:
            print(
                f"{name}: mediana {statistics.median(waits):.0f} ms, peor {max(waits)} ms, "
                f"{len(waits)} turnos"
            )
    sent = ", ".join(f"{count} de {name}" for name, count in requests.sent.items())
    print(f"Peticiones: {sent}. Costo estimado: USD {requests.cost:.3f}")


if __name__ == "__main__":
    asyncio.run(main())
