"""Graba las llamadas de ejemplo del panel, con el servidor real y respuestas de guion.

uv run python -m koro.relay_sim.record            # todas; tarda unos dos minutos
uv run python -m koro.relay_sim.record gas.en     # solo una

Cada archivo trae los cambios tal como los recibe el panel, con el segundo en que llegaron.
"""

import asyncio
import json
import sys
from pathlib import Path
from time import perf_counter
from typing import Any

from koro.contracts import TurnOutput
from koro.contracts.common import Language
from koro.mcp_mocks import Script
from koro.runtime.panel import CHARS_PER_SECOND, Panel
from koro.runtime.services import open_services

from .brain import Reply, ScriptedBrain
from .demo import CALLER, REPLIES
from .phone import Phone, call
from .server import local_server

FOLDER = Path(__file__).parents[3] / "apps" / "dashboard" / "public" / "examples"
AFTER = 4.0
"""Segundos que se sigue grabando tras la última frase."""

LEAK = {"leak_source": "bathroom ceiling", "still_flowing": True, "near_electricity": False}

REPLIES_EN = [
    Reply("I'm with you. Water is coming through the bathroom ceiling. "
          "Please enter your PIN on the keypad.", "verify"),
    Reply("Thank you. I'm passing you to Marco, from Dispatch. He already knows about the leak.",
          "handoff", handoff="dispatch"),
    Reply("This is Marco. I know water is coming through your ceiling. "
          "Is there water near any outlets or lights?", "protect"),
    Reply("Good. Do you give permission to enter your unit?", "complete_fields", fields=LEAK),
    Reply("I'll create an order for the ceiling leak, with permission to enter. Is that right?",
          "confirm_order", fields={"entry_allowed": True}),
    Reply("I'm on it. Creating the order.", "create_order", action="crear_orden"),
    Reply("The order is created. Now I'm calling the technician on duty.", "call_technician",
          action="llamar_tecnico"),
    Reply("The technician accepted. I'm texting you the arrival time.", "notify",
          action="enviar_sms"),
    Reply("Done: the order is created, the technician is on the way, and the text was delivered. "
          "Anything else?", "close"),
]  # fmt: skip

CALLER_EN = [
    ("¿Qué está pasando?", "Hi, there is water coming through my bathroom ceiling"),
    ("enter your PIN", "#2468"),
    ("near any outlets", "No, nothing like that"),
    ("permission to enter", "Yes, that is fine"),
    ("Is that right?", "Yes, that's right"),
]

type Lines = list[tuple[str, str]]

EXAMPLES: dict[str, tuple[Language, list[TurnOutput], Lines, str]] = {
    "leak.en": ("en", REPLIES_EN, CALLER_EN, "Anything else?"),
    "leak.es": ("es", REPLIES, CALLER, "¿Necesitas algo más?"),
    "gas.en": ("en", [], [("¿Qué está pasando?", "Hi, my kitchen smells like gas")], ""),
    "gas.es": ("es", [], [("¿Qué está pasando?", "Hola, huele a gas en mi cocina")], ""),
}
"""Idioma, lo que responde KORO, lo que dice la persona y la última frase. Sin última frase, la
llamada termina sola: pasa a una persona."""


async def talk(phone: Phone, lines: Lines, last: str) -> None:
    """Al ritmo de una llamada: nadie contesta antes de que KORO termine de hablar."""

    async def listen(cue: str) -> None:
        while heard := await phone.heard.get():
            await asyncio.sleep(len(heard.text) / CHARS_PER_SECOND)
            if cue and cue.lower() in heard.text.lower():
                return
        if cue:
            raise ConnectionError(f"la llamada terminó sin decir {cue!r}")

    for cue, answer in lines:
        await listen(cue)
        if answer.startswith("#"):
            await asyncio.sleep(2)
            await phone.press(answer[1:] + "#")
        else:
            await asyncio.sleep(0.6)
            await phone.say(answer, pause=len(answer) / CHARS_PER_SECOND)
    await listen(last)


async def record(name: str) -> list[dict[str, Any]]:
    language, replies, lines, last = EXAMPLES[name]
    script = Script(technician_seconds=6, sms_seconds=2, human_seconds=5)
    frames: list[dict[str, Any]] = []
    before: dict[str, Any] = {}
    panels: list[Panel] = []

    async def watch() -> None:
        """Solo lo que cambió desde el cuadro anterior: entero ocuparía diez veces más."""
        started: float | None = None
        async for _ in panels[0].changes():
            for view in panels[0].views(private=True):
                now = view.model_dump(mode="json")
                changed = {
                    key: value
                    for key, value in now.items()
                    if key not in before or before[key] != value
                }
                if changed:
                    started = started or perf_counter()
                    second = round(perf_counter() - started, 2)
                    frames.append({"second": second, "change": changed})
                    before.update(now)

    brain = ScriptedBrain(replies)
    async with (
        asyncio.timeout(180),
        local_server(
            lambda: open_services("buildings", brain=brain, script=script, env={}), panels.append
        ) as url,
    ):
        watching = asyncio.create_task(watch())
        async with call(url, "caller_4b", language) as phone:
            await talk(phone, lines, last)
            await asyncio.sleep(AFTER)
        await asyncio.sleep(0.5)  # Que alcance a verse que terminó.
        watching.cancel()
    return frames


async def main(names: list[str]) -> None:
    FOLDER.mkdir(parents=True, exist_ok=True)
    recorded = await asyncio.gather(*(record(name) for name in names))
    for name, frames in zip(names, recorded, strict=True):
        path = FOLDER / f"{name}.json"
        text = json.dumps(frames, ensure_ascii=False, separators=(",", ":"))
        path.write_text(text + "\n", encoding="utf-8")
        print(f"{path.name}: {len(frames)} cambios en {frames[-1]['second']:.0f} s")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:] or [*EXAMPLES]))
