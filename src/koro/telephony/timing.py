"""Cuánto espera de verdad quien llama, visto desde el servidor. RNF-01.

Twilio avisa cuándo la persona deja de hablar y cuándo empieza a sonar KORO (`speaker-events`).
Cada aviso tarda en llegar hasta aquí: no incluye el último tramo del teléfono.
"""

import logging
import statistics
import time
from collections.abc import Callable
from dataclasses import dataclass

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Wait:
    """Un turno, en milisegundos."""

    confirm: int | None
    """Desde que la persona calla hasta que Twilio da la frase por terminada."""
    think: int
    """Hasta el primer texto de KORO."""
    speak: int
    """Hasta que empieza a sonar."""

    @property
    def total(self) -> int:
        return (self.confirm or 0) + self.think + self.speak


class Stopwatch:
    """Uno por llamada."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self.waits: list[Wait] = []
        self._silent: float | None = None
        self._prompted: float | None = None
        self._replied: float | None = None

    def speaker(self, name: str, on: bool) -> None:
        if name == "clientSpeaking":
            self._silent = None if on else self._clock()
        elif name == "agentSpeaking" and on:
            self._sounding()

    def prompted(self) -> None:
        """Llegó la frase final."""
        self._prompted, self._replied = self._clock(), None

    def replied(self) -> None:
        """Salió texto hacia Twilio. Solo cuenta el primero."""
        if self._prompted is not None and self._replied is None:
            self._replied = self._clock()

    def summary(self) -> str:
        """Medianas de la llamada, sin nada de lo que se dijo."""
        if not self.waits:
            return "tiempos: ningún turno medido"
        parts = {
            "total": [wait.total for wait in self.waits if wait.confirm is not None],
            "Twilio confirma": [wait.confirm for wait in self.waits if wait.confirm is not None],
            "KORO piensa": [wait.think for wait in self.waits],
            "la voz arranca": [wait.speak for wait in self.waits],
        }
        found = [
            f"{name} {statistics.median(values):.0f} ms" for name, values in parts.items() if values
        ]
        return f"tiempos, mediana de {len(self.waits)} turnos: " + ", ".join(found)

    def _sounding(self) -> None:
        if self._prompted is None or self._replied is None:
            return
        silent = self._silent if self._silent and self._silent <= self._prompted else None
        wait = Wait(
            confirm=None if silent is None else _ms(self._prompted - silent),
            think=_ms(self._replied - self._prompted),
            speak=_ms(self._clock() - self._replied),
        )
        self._prompted = self._replied = None
        self.waits.append(wait)
        log.info(
            "turno %d: Twilio confirma %s ms, KORO piensa %d ms, la voz arranca %d ms",
            len(self.waits),
            "?" if wait.confirm is None else wait.confirm,
            wait.think,
            wait.speak,
        )


def _ms(seconds: float) -> int:
    return round(seconds * 1000)
