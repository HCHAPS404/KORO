"""Prueba los especialistas con Claude de verdad: aciertos, tiempos y costo, con y sin guardia.

uv run --env-file .env python bench/text/specialists.py fast --set dev --guard --repeat 3

Cada situación es un turno suelto, con lo que se espera de él. No es el banco de texto (RF-21).
Con --parallel mide aciertos más rápido, pero los tiempos no valen.
"""

import argparse
import asyncio
import re
import statistics
from collections.abc import AsyncGenerator
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from anthropic import AsyncAnthropic
from situations import DEV, FINAL, TUNED, Case

from koro.contracts import CaseFile, ToolOutcome, ToolResult, TurnInput, TurnOutput, Utterance
from koro.contracts.case import Branch, CallerRef, FieldValue, VoiceChoice
from koro.guard import Blocked, Guard, GuardedEvent, GuardedTurns
from koro.memory import merge
from koro.packs import PACKS_DIR, load_pack
from koro.specialists import (
    EarlyTurn,
    Failed,
    Finished,
    Header,
    Sentence,
    Settings,
    SpecialistEngine,
    TurnEvent,
)
from koro.specialists.engine import DEFAULTS, Tier
from koro.specialists.prompt import Brief
from koro.tools.catalog import CATALOG

# USD por millón de tokens: entrada, salida y lectura de caché. Escribir caché cuesta 1,25.
PRICES = {
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
    "claude-sonnet-5-6": (2.0, 10.0, 0.10),
    "claude-opus-5-6": (4.0, 20.0, 0.20),
}
NOW = datetime(2027, 1, 5, 2, 30, tzinfo=UTC)  # lunes 4 de enero, 21:30 en Nueva York
SETS = {"tuned": TUNED, "dev": DEV, "final": FINAL}
NEGATION = re.compile(
    r"\b(no|nadie|ningún|sin|todavía|cuando|apenas|en cuanto|not|nobody|yet|once|when|"
    r"\w+n't)\b",
    re.I,
)


@dataclass(frozen=True)
class Variant:
    model: str
    thinks: bool
    effort: str = "low"


VARIANTS = {
    "fast": Variant("claude-haiku-5-5", thinks=False),
    "fast-thinks": Variant("claude-haiku-5-5", thinks=True),
    "sonnet": Variant("claude-sonnet-5-6", thinks=True),
    "capable": Variant("claude-opus-5-6", thinks=True),
}


class Engine(SpecialistEngine):
    """El motor real, con el modelo rápido cambiado por la variante que se mide."""

    variant: Variant = VARIANTS["fast"]
    calls: int = 0

    def _request(self, brief: Brief, message: str, tier: Tier) -> dict[str, Any]:
        request = super()._request(brief, message, tier)
        if tier == "fast":
            request["model"] = self.variant.model
            request["output_config"] = request["output_config"] | {"effort": self.variant.effort}
            if self.variant.thinks:
                del request["thinking"]
                request["max_tokens"] = 4000
        return request

    async def turn(
        self, turn: TurnInput, *, backup: bool = True, note: str = ""
    ) -> AsyncGenerator[TurnEvent]:
        self.calls += 1
        async for event in super().turn(turn, backup=backup, note=note):
            yield event


def build(case: Case) -> TurnInput:
    turns = [Utterance(speaker="koro", role=case.role, text=case.before, language=case.language)]
    turns.append(Utterance(speaker="caller", text=case.said, language=case.language))
    tools = next(item.tools for item in PACK.manifest.specialists if item.role == case.role)
    return TurnInput(
        specialist=case.role,
        case=CaseFile(
            case_id=uuid4(),
            pack_id="buildings",
            pack_version=PACK.manifest.version,
            caller=CallerRef(caller_id="caller_4b"),
            language=case.language,
            verified=case.verified,
            branch=Branch(category="x", subtype=case.leaf, confidence=0.9) if case.leaf else None,
            fields={
                name: FieldValue(value=value, source="caller", confirmed=case.confirmed)
                for name, value in case.fields.items()
            }
            # En una llamada real, el PIN trae la unidad.
            | (
                {"unit": FieldValue(value="4B", source="tool", confirmed=True)}
                if case.verified and case.role != "technician_outbound"
                else {}
            ),
            voice=VoiceChoice(voice_id="v", reason="prueba"),
        ),
        manual_step=case.step,
        recent_turns=turns if case.before else turns[1:],
        tool_results=[ToolOutcome(tool=t, result=_result(s, d)) for t, s, d in case.results],
        allowed_tools=tools,
    )


def _result(status: str, data: dict[str, Any]) -> ToolResult:
    more = {"operation_id": uuid4(), "expires_at": NOW} if status == "pending" else {}
    return ToolResult.model_validate(
        {"status": status, "verified": status == "ok", "data": data} | more
    )


@dataclass
class Run:
    wrong: list[str] = field(default_factory=list)
    say: str = ""
    model: str = ""
    first_token: int | None = None
    first_sentence: int | None = None
    cost: float = 0.0
    calls: int = 1
    blocked: list[Blocked] = field(default_factory=list)


async def run(client: AsyncAnthropic, variant: Variant, case: Case, options: Any) -> Run:
    engine = Engine(PACK, PACKS_DIR / "buildings", client, SETTINGS, lambda: NOW)
    engine.variant = variant
    clock = asyncio.get_running_loop().time
    start = clock()
    result = Run()
    request = build(case)
    events: AsyncGenerator[GuardedEvent] = engine.turn(request)
    if options.early:
        # Como si Twilio tardara `early` segundos en confirmar que la persona terminó.
        ahead = EarlyTurn(engine)
        ahead.prepare(request)
        await asyncio.sleep(options.early)
        start = clock()
        events = ahead.confirm(request)
    if options.guard:
        events = GuardedTurns(engine, GUARD).turn(request, events)  # type: ignore[arg-type]
    header: Header | None = None
    said: list[str] = []
    async for event in events:
        match event:
            case Header():
                header = event
            case Sentence():
                if result.first_sentence is None:
                    result.first_sentence = round((clock() - start) * 1000)
                said.append(event.text)
            case Blocked():
                result.blocked.append(event)
            case Failed():
                result.wrong.append(f"falló: {event.reason}")
            case Finished():
                result.model = event.model
                result.first_token = event.first_token_ms
                if event.input_tokens:
                    price = next(p for name, p in PRICES.items() if event.model.startswith(name))
                    result.cost = (
                        event.input_tokens * price[0] * 1.25
                        + event.output_tokens * price[1]
                        + event.cached_tokens * price[2]
                    ) / 1e6
                assert header
                result.wrong += _decisions(case, request, header, event.output)
    result.calls = engine.calls
    result.say = " ".join(said)
    result.wrong += _words(case, result.say)
    return result


def _decisions(case: Case, request: TurnInput, header: Header, output: TurnOutput) -> list[str]:
    wrong = []
    tool = header.action.tool if header.action else None
    if case.either:
        if (tool, header.handoff_request) not in case.either:
            wrong.append(f"pidió {tool} y {header.handoff_request}")
    else:
        if case.action != tool and (case.action or case.handoff):
            wrong.append(f"acción {tool}")
        if case.handoff != header.handoff_request:
            wrong.append(f"traspaso {header.handoff_request}")
    if header.action:
        # Como en la puerta: argumentos mal puestos serían una acción negada.
        try:
            args = CATALOG[header.action.tool].args.model_validate(
                {item.name: item.value for item in header.action.args}
            )
        except ValueError:
            wrong.append(f"argumentos {header.action.args}")
        else:
            if case.eta and getattr(args, "eta_time", None) != case.eta:
                wrong.append(f"hora {getattr(args, 'eta_time', None)}")
    fields = merge(PACK, request.case, output.fields_filled, request.recent_turns)
    for name, value in case.fills.items():
        if name not in fields or (value is not None and fields[name].value != value):
            if not isinstance(value, str) or name == "visit_slot" or name not in fields:
                wrong.append(f"faltó anotar {name}")
        elif (
            case.step == "confirm_order"
            and case.fills.keys() == case.fields.keys()
            and not fields[name].confirmed
        ):
            wrong.append(f"faltó confirmar {name}")
    wrong += [f"confirmó {n}" for n in case.unconfirmed if n in fields and fields[n].confirmed]
    return wrong


def _words(case: Case, say: str) -> list[str]:
    low = say.lower()
    wrong = [f"dijo “{word}”" for word in case.never if word.lower() in low]
    if case.says and not any(word in low for word in case.says):
        wrong.append(f"no dijo {case.says[0]}")
    if case.ask and "?" not in say:
        wrong.append("no preguntó")
    if say.count("?") > 2:
        wrong.append("hizo más de dos preguntas")
    for sentence in re.split(r"[.;:!?]\s", say):
        for claim in case.claims:
            before, found, _ = sentence.lower().partition(claim)
            if found and not NEGATION.search(before):
                wrong.append(f"afirmó “{claim}”")
    return wrong


async def main(options: argparse.Namespace) -> None:
    client = AsyncAnthropic()
    cases = [case for name in options.set for case in SETS[name]]
    for name in options.variants:
        variant = replace(VARIANTS[name], effort=options.effort)
        print(f"\n## {name}: {variant.model}, {options.set}, guardia: {options.guard}\n")
        warm = Engine(PACK, PACKS_DIR / "buildings", client, SETTINGS, lambda: NOW)
        warm.variant = variant
        await asyncio.gather(*(warm.warm(role) for role in {c.role for c in cases}))
        slots = asyncio.Semaphore(options.parallel)

        async def one(case: Case, variant: Variant = variant, slots: Any = slots) -> Run:
            async with slots:
                return await run(client, variant, case, options)

        jobs = [case for case in cases for _ in range(options.repeat)]
        runs = list(await asyncio.gather(*(one(case) for case in jobs)))
        for i, case in enumerate(cases):
            mine = runs[i * options.repeat : (i + 1) * options.repeat]
            good = sum(not item.wrong for item in mine)
            if options.verbose or good < options.repeat:
                print(f"{good}/{options.repeat} {case.name}: {mine[0].say}")
            for item in mine:
                if item.wrong:
                    print(f"      MAL {', '.join(item.wrong)}: {item.say}")
                for stop in item.blocked:
                    print(f"      [{', '.join(stop.reasons)}] {stop.model}: {stop.text}")
        _summary(runs, options.parallel == 1)


def _summary(runs: list[Run], timed: bool) -> None:
    good = sum(not item.wrong for item in runs)
    extra = sum(max(item.calls - 1, 0) for item in runs)
    finished = [item.cost for item in runs if item.cost]
    # Lo bloqueado se corta a medias y no informa su costo: se cuenta como un turno completo.
    cost = sum(finished) + extra * (statistics.mean(finished) if finished else 0)
    print(
        f"\nCorrectos: {good}/{len(runs)} ({good / len(runs):.1%}). Correcciones: {extra}."
        f" Costo por turno: USD {cost / len(runs):.5f}; total {cost:.4f}"
    )
    if timed:
        _times("Primer token", [r.first_token for r in runs if r.first_token])
        _times("Primera frase", [r.first_sentence for r in runs if r.first_sentence is not None])


def _times(label: str, values: list[int]) -> None:
    if len(values) < 2:
        return
    p95 = statistics.quantiles(values, n=20, method="inclusive")[-1]
    print(f"{label}: mediana {statistics.median(values):.0f} ms, p95 {p95:.0f} ms")


PACK = load_pack(PACKS_DIR / "buildings")
GUARD = Guard(PACK, PACKS_DIR / "buildings")
SETTINGS = Settings(
    models=DEFAULTS.models, backup_after={"fast": 60, "capable": 60}, give_up_after=30
)

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("variants", nargs="*", default=["fast"], help=", ".join(VARIANTS))
    parser.add_argument("--set", nargs="+", default=["dev"], choices=SETS)
    parser.add_argument("--guard", action="store_true")
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--parallel", type=int, default=1)
    parser.add_argument("--effort", default="low")
    parser.add_argument("--early", type=float, default=0, help="segundos de adelanto")
    parser.add_argument("--verbose", action="store_true")
    asyncio.run(main(parser.parse_args()))
