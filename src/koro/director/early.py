"""El cerebro de una llamada: piensa mientras la persona todavía habla. RNF-01."""

import asyncio
import re
from collections.abc import AsyncGenerator
from contextlib import aclosing

from koro.contracts import TurnInput
from koro.guard import GuardedEvent, GuardedTurns, masked
from koro.specialists import EarlyTurn
from koro.specialists.early import MAX_DRAFTS, SETTLE
from koro.understanding import Heard


class EarlyBrain:
    """Uno por llamada. Adelanta el turno y la segunda lectura; nada suena hasta `turn`."""

    def __init__(self, guarded: GuardedTurns, early: EarlyTurn, *, ahead: bool = True) -> None:
        self._ahead = ahead
        self._guarded, self._early = guarded, early
        self._heard: list[object] | None = None
        self._settling: asyncio.Task[None] | None = None
        self._reading: asyncio.Task[Heard | None] | None = None
        self._readings = 0

    def prepare(self, turn: TurnInput) -> None:
        """Con cada transcripción parcial."""
        if not self._ahead:
            return
        turn = masked(turn)
        self._early.prepare(turn)
        if (heard := _heard(turn)) != self._heard:
            self._forget()
            self._heard = heard
            self._settling = asyncio.create_task(self._read(turn))

    async def turn(self, turn: TurnInput) -> AsyncGenerator[GuardedEvent]:
        turn = masked(turn)
        reading = None
        if self._heard == _heard(turn):
            reading, self._reading = self._reading, None
        self._forget()
        self._readings = 0
        first = self._early.confirm(turn)
        try:
            async with aclosing(self._guarded.turn(turn, first, reading)) as events:
                async for event in events:
                    yield event
        finally:
            await first.aclose()
            await self._early.cancel()

    async def cancel(self) -> None:
        """Al colgar, o si lo que se oyó no lo contesta un especialista."""
        self._forget()
        self._readings = 0
        await self._early.cancel()

    async def _read(self, turn: TurnInput) -> None:
        await asyncio.sleep(SETTLE)
        if self._readings < MAX_DRAFTS:
            self._readings += 1
            self._reading = self._guarded.listen(turn)

    def _forget(self) -> None:
        for task in (self._settling, self._reading):
            if task:
                task.cancel()
        self._heard = self._settling = self._reading = None


def _heard(turn: TurnInput) -> list[object]:
    """Lo que mira la segunda lectura, sin la puntuación que agrega la transcripción final."""
    turns = [(item.speaker, item.text, item.language) for item in turn.recent_turns]
    if turns and turns[-1][0] == "caller":
        words = re.sub(r"[.,;:¡!…。、，！]", " ", turns[-1][1]).casefold().split()
        turns[-1] = ("caller", " ".join(words), turns[-1][2])
    return [turn.specialist, turn.case.branch, turn.summary, *turns]
