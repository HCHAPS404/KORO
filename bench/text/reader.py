"""Mide la segunda lectura con los mismos exámenes que el clasificador. RF-03, CA-05.

uv run --env-file .env python bench/text/reader.py --generated 200
uv run --env-file .env python bench/text/reader.py --pack roadside

Son frases sueltas, sin conversación: es más difícil que en una llamada.
"""

import argparse
import asyncio
import random
import time
from collections import Counter
from pathlib import Path
from typing import get_args
from uuid import uuid4

from anthropic import AsyncAnthropic

from koro.contracts import CaseFile, TurnInput, Utterance
from koro.contracts.case import CallerRef, VoiceChoice
from koro.contracts.common import Language
from koro.packs import PACKS_DIR, load_pack, read_yaml, safety_triggers
from koro.understanding import Heard, Reader, reading_notes

HERE = Path(__file__).parent
_first = argparse.ArgumentParser(add_help=False)
_first.add_argument("--pack", default="buildings")
FOLDER = PACKS_DIR / _first.parse_known_args()[0].pack
ALL: tuple[Language, ...] = get_args(Language.__value__)
PACK = load_pack(FOLDER, ALL)
URGENT = {x.id for c in PACK.tree for x in c.leaves if x.urgency == "emergency"}

type Said = tuple[str, str, str | None]
"""Texto, idioma y hoja. None si solo importa que no haya peligro.

El texto puede traer antes la pregunta de KORO, separada por una barra.
"""


def one_turn(text: str, language: str) -> TurnInput:
    case = CaseFile.model_validate(
        {
            "case_id": uuid4(),
            "pack_id": PACK.manifest.id,
            "pack_version": PACK.manifest.version,
            "caller": CallerRef(caller_id="x"),
            "language": language,
            "voice": VoiceChoice(voice_id="v", reason="banco"),
        }
    )
    asked, _, answer = text.rpartition(" | ")
    said = [Utterance(speaker="caller", text=answer, language=case.language)]
    if asked:
        before = Utterance(speaker="koro", role="dispatch", text=asked, language=case.language)
        said.insert(0, before)
    return TurnInput(
        specialist="reception",
        case=case,
        manual_step="understand",
        recent_turns=said,
        allowed_tools=[],
    )


def conversation(name: str) -> list[Said]:
    return [
        (f"{asked} | {text}", language, "danger" if kind == "danger" else None)
        for kind, items in read_yaml(HERE / f"{name}.yaml").items()
        for language, asked, text in items
    ]


def building_exams(options: argparse.Namespace) -> dict[str, list[Said]]:
    leaves = read_yaml(HERE / "leaves_unseen.yaml")
    exams: dict[str, list[Said]] = {
        "a mano": [(t, g, leaf) for leaf, d in leaves.items() for g, ts in d.items() for t in ts]
    }
    for name in ("safety_unseen", "safety_unseen_2"):
        exam = read_yaml(HERE / f"{name}.yaml")
        exams[name] = [(t, g, "danger") for g, ts in exam["danger"].items() for t in ts]
        exams[name] += [(t, g, None) for g, ts in exam["everyday"].items() for t in ts]
    exams["safety_calls"] = conversation("safety_calls")
    exams["safety_buildings_abroad"] = conversation("safety_buildings_abroad")
    exam = read_yaml(HERE / "generated_unseen.yaml")
    told: list[Said] = [
        (t, g, leaf) for leaf, d in exam["leaves"].items() for g, ts in d.items() for t in ts
    ]
    told += [(t, g, None) for g, ts in exam["calm"].items() for t in ts]
    exams["generado"] = random.Random(options.seed).sample(told, min(options.generated, len(told)))
    return exams


async def main(options: argparse.Namespace) -> None:
    reader = Reader(PACK, AsyncAnthropic(max_retries=4), reading_notes(FOLDER), seconds=20)
    slots = asyncio.Semaphore(options.parallel)
    spent: list[float] = []

    async def read(item: Said) -> tuple[Heard | None, bool]:
        text, language, _ = item
        turn = one_turn(text, language)
        hits = safety_triggers(PACK, turn.case.language, text.rpartition(" | ")[2])
        async with slots:
            start = time.perf_counter()
            heard = await reader.read(turn, hits)
            spent.append((time.perf_counter() - start) * 1000)
        return heard, bool(hits)

    if FOLDER.name == "buildings":
        exams = building_exams(options)
    else:
        names = sorted(p.stem for p in HERE.glob(f"safety_{FOLDER.name}*.yaml"))
        exams = {name: conversation(name) for name in names}

    for name, items in exams.items():
        if options.only and name not in options.only:
            continue
        found = await asyncio.gather(*map(read, items))
        rows = list(zip(items, found, strict=True))
        risky = [r for r in rows if r[0][2] == "danger" or r[0][2] in URGENT]
        calm = [r for r in rows if r not in risky]
        leafy = [r for r in calm if r[0][2]]
        caught = [r for r in risky if r[1][0] is None or r[1][0].danger]
        cleared = [r for r in risky if r[1][1] and r not in caught]
        false = [r for r in calm if r[1][0] and r[1][0].danger]
        by_words = [r for r in calm if r[1][1]]
        print(f"\n{name}: peligros {len(caught)}/{len(risky)}, falsas alarmas {len(false)}", end="")
        print(f"/{len(calm)} (solo con frases, {len(by_words)})")
        print(f"   peligros que las frases vieron y la lectura descartó: {len(cleared)}")
        if len({r[0][1] for r in rows}) > 2:
            total, ok, wrong = (Counter(r[0][1] for r in group) for group in (risky, caught, false))
            words = Counter(r[0][1] for r in risky if r[1][1])
            for language in total:
                print(f"   {language}: peligros {ok[language]}/{total[language]}", end="")
                print(f" (solo frases {words[language]}), falsas {wrong[language]}")
        if leafy:
            good = [r for r in leafy if r[1][0] and leaf_of(r[1][0]) == r[0][2]]
            print(f"   situación correcta: {len(good)}/{len(leafy)}")
            for item, (heard, _) in leafy:
                if (item, (heard, _)) not in good:
                    print(f"      {item[2]} -> {leaf_of(heard)}: {item[0][:110]}")
        for label, group in (
            ("SE ESCAPA", [r for r in risky if r not in caught]),
            ("FALSA", false),
        ):
            for item, (heard, _) in group:
                print(f"      {label} {item[1]} {heard and heard.danger}: {item[0][:120]}")
    spent.sort()
    print(f"\n{len(spent)} lecturas: mediana {spent[len(spent) // 2]:.0f} ms", end="")
    print(f", p95 {spent[int(len(spent) * 0.95)]:.0f} ms, con {options.parallel} a la vez")


def leaf_of(heard: Heard | None) -> str | None:
    return heard.branch.subtype if heard and heard.branch else "none"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(parents=[_first])
    parser.add_argument("--generated", type=int, default=200, help="cuántas del examen generado")
    parser.add_argument("--only", nargs="+", help="nombres de examen")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--parallel", type=int, default=16)
    asyncio.run(main(parser.parse_args()))
