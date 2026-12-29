"""Habla con KORO por texto.

uv run python -m koro.relay_sim --demo                      # la llamada de María, sin llave
uv run --env-file .env python -m koro.relay_sim             # con Claude; tú escribes
uv run --env-file .env python -m koro.relay_sim --pack roadside
uv run python -m koro.relay_sim --url wss://…/relay         # contra otro servidor

Escribe para hablar, `#2468` para marcar en el teclado y Ctrl+D para colgar.
"""

import argparse
import asyncio
import os
import sys

from koro.mcp_mocks import Script, load_seed
from koro.runtime.services import open_services, pack_folder

from .brain import ScriptedBrain
from .demo import CALLER, LAST_WORDS, REPLIES
from .phone import Heard, Phone, call
from .server import local_server


def show(heard: Heard) -> None:
    waited = f"  [{heard.waited_ms} ms]" if heard.waited_ms is not None else ""
    print(f"\nKORO: {heard.text}{waited}", flush=True)


async def play(phone: Phone) -> None:
    for cue, answer in CALLER:
        while True:
            heard = await phone.heard.get()
            if heard is None:
                raise ConnectionError("la llamada terminó antes de tiempo")
            show(heard)
            if cue.lower() in heard.text.lower():
                break
        print(f"\nMaría: {answer}")
        await (phone.press(answer[1:] + "#") if answer.startswith("#") else phone.say(answer))
    while heard := await phone.heard.get():
        show(heard)
        if LAST_WORDS in heard.text:
            return


async def talk(phone: Phone, pause: float) -> None:
    async def listen() -> None:
        while heard := await phone.heard.get():
            show(heard)
        print("\n(La llamada terminó. Datos para la persona:", phone.handoff, ")")

    async def speak() -> None:
        while line := await asyncio.to_thread(sys.stdin.readline):
            text = line.strip()
            if text.startswith("#"):
                await phone.press(text[1:] + "#")
            elif text:
                await phone.say(text, pause)

    tasks = {asyncio.create_task(listen()), asyncio.create_task(speak())}
    _, waiting = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    for task in waiting:
        task.cancel()


async def main() -> None:
    parser = argparse.ArgumentParser(description="Simulador de llamadas de KORO")
    parser.add_argument("--demo", action="store_true", help="la llamada de María, sin Claude")
    parser.add_argument("--url", help="un servidor que ya está corriendo")
    parser.add_argument("--pack", default="buildings", help="sector: una carpeta de packs/")
    parser.add_argument("--caller", help="cliente de seed.yaml; si no, el primero del sector")
    parser.add_argument("--language", default="es", help="idioma que detectaría Twilio")
    parser.add_argument("--technician", choices=("accepts", "rejects", "no_answer"))
    parser.add_argument(
        "--pause", type=float, default=0.6, help="segundos que tarda Twilio en confirmar la frase"
    )
    args = parser.parse_args()
    if args.demo and args.pack != "buildings":
        parser.error("--demo es una llamada de edificios")
    customers = load_seed(pack_folder(args.pack)).customers
    known = customers[0].caller_ids[0] if customers else "caller_new"
    caller = args.caller or known

    if args.url:
        async with call(args.url, caller, args.language) as phone:
            await talk(phone, args.pause)
        return
    if not args.demo and not os.environ.get("ANTHROPIC_API_KEY"):
        sys.exit("Falta ANTHROPIC_API_KEY en .env. Sin llave puedes probar con --demo.")
    script = Script(technician=args.technician or "accepts")
    brain = ScriptedBrain(REPLIES) if args.demo else None
    print("Preparando a KORO…", flush=True)
    async with (
        local_server(lambda: open_services(args.pack, brain=brain, script=script)) as url,
        call(url, caller, args.language) as phone,
    ):
        async with asyncio.timeout(60 if args.demo else None):
            await (play(phone) if args.demo else talk(phone, args.pause))
    # El hilo que lee el teclado no se puede cancelar.
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    asyncio.run(main())
