"""Un especialista de guion, para probar la llamada completa sin llave ni costo."""

import re
from collections.abc import AsyncGenerator, Iterable
from typing import Any

from koro.contracts import TurnInput, TurnOutput
from koro.specialists import Failed, Finished, Header, Sentence, TurnEvent


def Reply(say: str, step: str, **changes: Any) -> TurnOutput:
    """Un turno del guion: `action` es el nombre de una herramienta y `fields`, un dict."""
    action = changes.get("action")
    confirmed = changes.get("confirmed", False)
    return TurnOutput.model_validate(
        {
            "confidence": 0.95,
            "handoff_request": changes.get("handoff"),
            "action": {"tool": action, "args": []} if action else None,
            "say": say,
            "fields_filled": [
                {"name": name, "value": value, "confirmed": confirmed}
                for name, value in changes.get("fields", {}).items()
            ],
            "next_step": step,
        }
    )


class ScriptedBrain:
    """Dice las respuestas en orden, sin mirar lo que oye. No prueba lo que decidiría Claude."""

    def __init__(self, replies: Iterable[TurnOutput]) -> None:
        self._replies = iter(replies)
        self.inputs: list[TurnInput] = []

    def prepare(self, turn: TurnInput) -> None: ...

    async def cancel(self) -> None: ...

    async def turn(self, turn: TurnInput) -> AsyncGenerator[TurnEvent]:
        self.inputs.append(turn)
        output = next(self._replies, None)
        if output is None:
            yield Failed("script_ended")
            return
        yield Header(output.confidence, output.handoff_request, output.action, "guion")
        for sentence in re.split(r"(?<=[.?!])\s+", output.say):
            yield Sentence(sentence)
        yield Finished(output, "guion", 0, 0, 0, 0, 0)
