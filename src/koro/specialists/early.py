"""Turno adelantado: se empieza a pensar antes de confirmar que la persona terminó. RNF-01."""

import asyncio
import re
from collections.abc import AsyncGenerator
from contextlib import aclosing
from datetime import datetime

from koro.contracts import TurnInput

from .engine import Failed, Finished, SpecialistEngine, TurnEvent, Waiting

SETTLE = 0.15
"""Cuánto debe quedarse quieta la transcripción para adelantar el turno."""
MAX_DRAFTS = 3
"""Borradores por turno de quien llama, sin contar `settle=0`: cada uno se paga."""


class EarlyTurn:
    """Uno por llamada. Nada de un borrador sale de aquí hasta `confirm`."""

    def __init__(self, engine: SpecialistEngine) -> None:
        self._engine = engine
        self._draft: _Draft | None = None
        self._drafts = 0

    def prepare(self, turn: TurnInput, settle: float = SETTLE) -> None:
        """Con cada transcripción parcial. `settle=0` si Twilio ya cree que terminó de hablar."""
        if turn.specialist == "safety":
            return
        now = self._engine.local_time()
        key = _key(self._engine, turn, now)
        if self._draft and self._draft.key == key:
            if settle == 0:
                self._draft.hurry.set()
            return
        self._drop()
        self._draft = _Draft(self, turn, key, now, settle)

    async def confirm(self, turn: TurnInput) -> AsyncGenerator[TurnEvent]:
        """El turno definitivo, con los mismos eventos y plazos que `SpecialistEngine.turn`.

        Los plazos cuentan desde aquí. Si lo que se oyó cambió, empieza de cero.
        """
        draft, self._draft, self._drafts = self._draft, None, 0
        waited = False
        if draft and draft.usable and draft.key == _key(self._engine, turn, draft.now):
            limits = self._engine.settings
            loop = asyncio.get_running_loop()
            start = loop.time()
            marks = [start + limits.waiting_after, start + limits.backup_for(turn.model_tier)]
            event: TurnEvent | None = None
            try:
                while event is None and marks:
                    try:
                        async with asyncio.timeout_at(marks[0]):
                            event = await draft.events.get()
                    except TimeoutError:
                        marks.pop(0)
                        if not waited:
                            waited = True
                            yield Waiting()
                # Si falló antes de sonar, aún se puede empezar de nuevo sin que se note.
                while event is not None and not isinstance(event, Failed):
                    yield event
                    if isinstance(event, Finished):
                        return
                    event = await draft.events.get()
                    if isinstance(event, Failed):
                        yield event
                        return
            finally:
                await draft.stop()
            # El borrador tardó o falló: sigue el otro modelo.
            other = "capable" if turn.model_tier == "fast" else "fast"
            turn = turn.model_copy(update={"model_tier": other})
        elif draft:
            await draft.stop()

        async with aclosing(self._engine.turn(turn)) as events:
            async for event in events:
                if not (waited and isinstance(event, Waiting)):
                    yield event

    async def cancel(self) -> None:
        """Al colgar o si el turno ya no toca."""
        draft, self._draft, self._drafts = self._draft, None, 0
        if draft:
            await draft.stop()

    def _drop(self) -> None:
        if self._draft:
            self._draft.task.cancel()
            self._draft = None

    def allow(self) -> bool:
        if self._drafts >= MAX_DRAFTS:
            return False
        self._drafts += 1
        return True


class _Draft:
    def __init__(
        self, owner: EarlyTurn, turn: TurnInput, key: str, now: datetime, settle: float
    ) -> None:
        self.key = key
        self.now = now
        self.usable = False
        """Ya salió la petición y no ha fallado."""
        self.hurry = asyncio.Event()
        if settle == 0:
            self.hurry.set()
        self.events: asyncio.Queue[TurnEvent] = asyncio.Queue()
        self.task = asyncio.create_task(self._run(owner, turn, settle))

    async def _run(self, owner: EarlyTurn, turn: TurnInput, settle: float) -> None:
        try:
            async with asyncio.timeout(settle or None):
                await self.hurry.wait()
        except TimeoutError:
            pass
        if not self.hurry.is_set() and not owner.allow():
            return
        self.usable = True
        # Sin respaldo: no se paga el modelo caro por algo que quizá se descarte.
        async with aclosing(owner._engine.turn(turn, backup=False)) as events:
            async for event in events:
                if isinstance(event, Failed):
                    self.usable = False
                if not isinstance(event, Waiting):
                    self.events.put_nowait(event)

    async def stop(self) -> None:
        self.task.cancel()
        await asyncio.gather(self.task, return_exceptions=True)


def _key(engine: SpecialistEngine, turn: TurnInput, now: datetime) -> str:
    """Lo que leería el modelo, sin contar mayúsculas, comas ni puntos de lo último que se dijo.

    Los signos de pregunta sí cuentan: “ya viene” y “¿ya viene?” piden respuestas distintas.
    """
    turns = turn.recent_turns
    if turns and turns[-1].speaker == "caller":
        text = " ".join(re.sub(r"[.,;:¡!…。、，！]", " ", turns[-1].text).casefold().split())
        last = turns[-1].model_copy(update={"text": text})
        turn = turn.model_copy(update={"recent_turns": [*turns[:-1], last]})
    return f"{turn.specialist} {turn.model_tier} {engine.message(turn, now)}"
