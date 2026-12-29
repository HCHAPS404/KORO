"""Cuánto se gana pensando antes de que la persona termine de hablar, con Claude de verdad. RNF-01.

uv run --env-file .env python bench/voice/early.py

Hace la misma llamada dos veces, sin adelantar y adelantando, contra el servidor real y con la
guardia puesta. Quien llama contesta según lo que pregunta KORO. Corta en el tope de peticiones.
"""

import argparse
import asyncio
import json
import os
import re
import statistics
import sys
import time
from collections import Counter
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace

import httpx2
from anthropic import AsyncAnthropic, DefaultAsyncHttpxClient

from koro.contracts import KoroEvent
from koro.director import Understanding
from koro.mcp_mocks import Script
from koro.packs import PACKS_DIR, load_pack
from koro.relay_sim.phone import Phone, call
from koro.relay_sim.server import local_server
from koro.runtime import Services
from koro.runtime.services import load_classifier, open_services

PROBLEM = "Hola, me está entrando agua por el techo del baño"
ANSWERS = (
    (r"confirm|correct|\bbien\b|de acuerdo|es así|cre[oe] la orden", "Sí, está bien"),
    (r"persona|alguien", "No, sigamos contigo"),
    (r"algo más", "No, eso es todo, gracias"),
    (r"enchufe|eléctric|electric|lámpara|cable", "No, no hay enchufes ni lámparas cerca"),
    (r"desde cuándo|hace cuánto|cuándo empezó", "Empezó hace como una hora"),
    (r"permiso|entrar|entren|permites|autoriza", "Sí, pueden entrar a mi apartamento"),
    (r"de dónde|qué parte|arriba", "Cae del techo del baño, creo que viene del piso de arriba"),
    (r"sigue|ahora|detuvo|saliendo|cayendo", "Sí, sigue cayendo agua"),
)
"""Lo que contesta la persona según la última pregunta de KORO; vale la primera que coincida."""
PIN = "2468#"
MAX_TURNS = 16
PER_CALL = {"haiku": 0.0002, "sonnet": 0.0045}
"""USD por petición, con margen sobre lo medido en specs/specialists.md."""
QUIET = 3.0
"""Segundos sin que KORO hable para que conteste la persona."""
LONGEST = 180
"""Segundos por llamada. Si pasan, algo se trabó: se avisa y se corta."""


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


@dataclass
class Run:
    first: list[int] = field(default_factory=list)
    """Hasta el primer sonido, aunque sea “un momento”."""
    answer: list[int] = field(default_factory=list)
    """Hasta la primera frase que sí contesta."""
    done: list[str] = field(default_factory=list)
    """Herramientas con el efecto comprobado."""
    blocked: list[str] = field(default_factory=list)
    alarms: list[str] = field(default_factory=list)
    """El protocolo de emergencia, y quién lo pidió."""


async def listen(phone: Phone, run: Run, *, timed: bool = False) -> str:
    """Todo lo que diga KORO hasta que se calle."""
    said: list[str] = []
    timeout = 15.0
    while True:
        try:
            async with asyncio.timeout(timeout):
                heard = await phone.heard.get()
        except TimeoutError:
            return " ".join(said)
        if heard is None:
            raise ConnectionError
        times = ""
        if heard.answered_ms is not None:
            times = f"  [{heard.answered_ms} ms"
            times += (
                f"; antes, relleno a los {heard.waited_ms} ms]"
                if heard.waited_ms != (heard.answered_ms)
                else "]"
            )
            if timed:
                run.answer.append(heard.answered_ms)
        if timed and heard.waited_ms is not None:
            run.first.append(heard.waited_ms)
        print(f"  KORO: {heard.text}{times}", flush=True)
        said.append(heard.text)
        timeout = QUIET


def reply(said: str, *, knows_pin: bool) -> str:
    """Lo que diría la persona. `PIN` si toca marcarlo."""
    if not knows_pin and re.search(r"\bPIN\b", said):
        return PIN
    questions = re.findall(r"¿([^?]+)\?", said)
    if not questions:
        return "Bueno, aquí espero"
    asked = questions[-1].lower()
    return next((say for words, say in ANSWERS if re.search(words, asked)), "No estoy seguro")


async def one_call(
    early: bool, pause: float, requests: Requests, understanding: Understanding
) -> Run:
    run = Run()

    def note(event: KoroEvent) -> None:
        payload = event.payload if isinstance(event.payload, dict) else {}
        if event.kind == "blocked":
            reasons = payload["reasons"]
            assert isinstance(reasons, list)
            run.blocked.append(", ".join(map(str, reasons)))
        elif event.kind == "verified_done":
            run.done.append("todo comprobado")
        elif event.kind == "protocol":
            # `source` dice qué red lo oyó: la frase, el clasificador, la segunda lectura…
            run.alarms.append(f"{payload['trigger']}, por {payload['source']}")

    http = DefaultAsyncHttpxClient(event_hooks={"request": [requests.count]})
    async with AsyncAnthropic(http_client=http) as client:

        @asynccontextmanager
        async def services() -> AsyncIterator[Services]:
            env = {**os.environ, "KORO_EARLY": "1" if early else "0"}
            script = Script(technician_seconds=1, sms_seconds=0.5)
            async with open_services(
                client=client, understanding=understanding, script=script, env=env
            ) as found:
                yield replace(found, emit=note)

        async with local_server(services) as url, call(url) as phone:
            knows_pin = False
            try:
                said = await listen(phone, run)
                line = PROBLEM
                for _ in range(MAX_TURNS):
                    if line == PIN:
                        knows_pin = True
                        print("  (marca el PIN)")
                        await phone.press(line)
                    else:
                        print(f"  Persona: {line}")
                        await phone.say(line, pause)
                    said = await listen(phone, run, timed=line != PIN)
                    if run.alarms or ("algo más" in said and run.done):
                        break
                    line = reply(said, knows_pin=knows_pin)
            except ConnectionError:
                print("  (KORO pasó la llamada a una persona)")
    print(f"  Trabajo comprobado: {'sí' if run.done else 'no'}")
    if run.alarms:
        # En este guion nadie corre peligro.
        print(f"  FALSA ALARMA, pasó a una persona: {'; '.join(run.alarms)}")
    print(f"  Frases que frenó la guardia: {'; '.join(run.blocked) or 'ninguna'}")
    return run


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pause", type=float, default=0.6, help="lo que tarda Twilio en confirmar")
    parser.add_argument("--max-requests", type=int, default=150)
    args = parser.parse_args()
    if not os.environ.get("ANTHROPIC_API_KEY"):
        sys.exit("Falta ANTHROPIC_API_KEY en .env.")
    print("Preparando el clasificador. En Windows puede tardar un minuto…", flush=True)
    began = time.perf_counter()
    folder = PACKS_DIR / "buildings"
    understanding = load_classifier(load_pack(folder), folder, os.environ.get("KORO_EMBEDDER"))
    print(f"Listo en {time.perf_counter() - began:.0f} s. Cada llamada toma cerca de un minuto.")
    requests = Requests(args.max_requests)
    results = {}
    for name, early in (("Sin adelantar", False), ("Adelantando", True)):
        print(f"\n## {name}\n", flush=True)
        try:
            async with asyncio.timeout(LONGEST):
                results[name] = await one_call(early, args.pause, requests, understanding)
        except TimeoutError:
            sys.exit(f"Se trabó: pasaron {LONGEST} s. Copia todo lo que salió arriba.")
    print("\n## Resultado\n")
    for name, run in results.items():
        if run.answer:
            fillers = sum(a != b for a, b in zip(run.first, run.answer, strict=False))
            print(
                f"{name}: respuesta de verdad, mediana {statistics.median(run.answer):.0f} ms y "
                f"peor {max(run.answer)} ms; primer sonido, mediana "
                f"{statistics.median(run.first):.0f} ms; {fillers} rellenos en "
                f"{len(run.answer)} turnos"
            )
    sent = ", ".join(f"{count} de {name}" for name, count in requests.sent.items())
    print(f"Peticiones: {sent}. Costo estimado: USD {requests.cost:.3f}")


if __name__ == "__main__":
    asyncio.run(main())
