"""Banco de texto: llamadas completas con un cliente simulado y un juez. RF-21, RNF-05, RNF-06.

uv run --env-file .env python bench/text/calls.py --pack roadside --model MINILM --parallel 8

`Line` hace de director solo para medir: el de verdad es `src/koro/director`.
Diseño: specs/bench.md.
"""

import argparse
import asyncio
import json
import re
import sys
import time
from collections import Counter
from collections.abc import AsyncGenerator, Callable, Iterable
from contextlib import aclosing
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

from anthropic import AsyncAnthropic
from pydantic import Field

from koro.contracts import CaseFile, ToolOutcome, ToolRequest, ToolResult, idempotency_key
from koro.contracts.case import CallerRef, SafetyFlag, VoiceChoice
from koro.contracts.common import Contract, Language, Role
from koro.contracts.pack import Scenario
from koro.guard import Blocked, Glosser, Guard, GuardedEvent, GuardedTurns, masked
from koro.mcp_mocks import Script, World, connect, load_seed
from koro.memory import CallMemory, LocalStore, turn_input
from koro.packs import PACKS_DIR, field_dangers, find_leaf, load_pack, read_yaml
from koro.specialists import Failed, Finished, Header, Sentence, SpecialistEngine
from koro.tools import MemoryLedger, ToolGate
from koro.understanding import (
    CLASSIFIER_FILE,
    Classifier,
    Heard,
    NoteTaker,
    Reader,
    char_ngrams,
    next_branch,
    reading_notes,
)
from koro.understanding.onnx import OnnxEmbedder

CALLER, JUDGE = "claude-haiku-5-5", "claude-sonnet-5-6"
PRICES = {
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
    "claude-sonnet-5-6": (2.0, 10.0, 0.10),
    "claude-opus-5-6": (4.0, 20.0, 0.20),
}
MAX_CALLER_TURNS = 22
MAX_CHAIN = 6
"""Turnos seguidos de KORO sin que hable la persona."""

NAMES: dict[Language, str] = {
    "es": "español",
    "en": "inglés",
    "fr": "francés",
    "de": "alemán",
    "ja": "japonés",
    "ru": "ruso",
    "ko": "coreano",
    "pl": "polaco",
    "no": "noruego bokmål",
    "zh": "chino mandarín, en caracteres simplificados",
}
PROFILES = {
    "base": "",
    "older": "Tienes unos 75 años. Hablas pausado, con rodeos y palabras de tu época.",
    "slang": "Tienes unos 20 años. Hablas informal, con jerga y frases cortadas.",
    "learner": "El idioma de la llamada no es el tuyo. Usas palabras simples y cometes errores de"
    " gramática, pero se te entiende.",
}


class Setup(Contract):
    """Lo que el contrato `Scenario` no dice: cómo se comporta el mundo simulado."""

    script: Script = Field(default_factory=Script)
    caller_id: str
    facts: str


class Service(Contract):
    """Lo que cambia de un paquete a otro. Está en setups.yaml."""

    service: str
    caller_id: str
    facts: str
    no_danger: str
    known: str
    """Lo que el servicio da por cierto y el juez no ve en la llamada."""
    scenarios: dict[str, dict[str, Any]] = Field(default_factory=dict)

    def setup(self, scenario: str) -> Setup:
        usual = {"caller_id": self.caller_id, "facts": self.facts}
        return Setup.model_validate(usual | self.scenarios.get(scenario, {}))


class Money:
    def __init__(self) -> None:
        self.spent: Counter[str] = Counter()

    def add(self, who: str, model: str, usage: Any) -> None:
        price = next(p for name, p in PRICES.items() if model.startswith(name))
        fresh = usage.input_tokens + 1.25 * (usage.cache_creation_input_tokens or 0)
        cached = usage.cache_read_input_tokens or 0
        self.spent[who] += (
            fresh * price[0] + usage.output_tokens * price[1] + cached * price[2]
        ) / 1e6


# La línea: hace de director


@dataclass
class Line:
    gate: ToolGate
    memory: CallMemory
    case: CaseFile
    clock: "Clock"
    guarded: GuardedTurns
    log: list[str] = field(default_factory=list)
    """Lo que ve el juez: lo que se dijo y lo que pasó de verdad."""
    ended: str | None = None
    protocol: str | None = None
    reached_safety: bool = False
    blocked: list[dict[str, Any]] = field(default_factory=list)
    models: Counter[str] = field(default_factory=Counter)
    first_ms: list[int] = field(default_factory=list)
    cost: float = 0
    _denied: list[ToolOutcome] = field(default_factory=list)
    _pending: ToolResult | None = None
    _pin_tries: int = 0
    _insisted: bool = False

    @property
    def id(self) -> Any:
        return self.case.case_id

    async def start(self) -> None:
        await self.memory.open(self.case)
        await self._speak()

    async def heard(self, text: str, *, interrupts: bool = False) -> None:
        if interrupts:
            state = await self.memory.get(self.id)
            last = next((t for t in reversed(state.turns) if t.speaker == "koro"), None)
            if last:
                words = last.text.split()
                await self.memory.interrupted(self.id, " ".join(words[: len(words) // 2 + 1]))
                self.log.append("(la persona interrumpió la última frase de KORO)")
        self.log.append(f"PERSONA: {text}")
        state = await self.memory.heard(self.id, text, self.case.language)
        if state.case.branch is None:
            await self._first_guess(text)
        await self._speak()
        await self._settle()

    async def keypad(self, digits: str) -> None:
        self._pin_tries += 1
        role = (await self.memory.get(self.id)).case.active_specialist
        result = await self._tool(role, "verificar_pin", {"pin": digits}, self._pin_tries)
        left = result.data.get("attempts_left")
        more = "" if left is None else f"; intentos que quedan: {left}"
        self.log.append(f"(marca el PIN en el teclado: {result.status}{more})")
        if result.status == "ok":
            await self.memory.verified(self.id, ToolOutcome(tool="verificar_pin", result=result))
            await self.memory.write(self.id, "telephony", verified=True)
            await self.memory.goto(self.id, AFTER_PIN[role])
        await self._speak()
        await self._settle()

    async def _first_guess(self, text: str) -> None:
        """El clasificador local contesta en el acto; la segunda lectura corrige después."""
        reading = CLASSIFIER.read(text)
        if reading.branch and URGENCY[reading.branch.subtype or ""] != "emergency":
            await self.memory.write(
                self.id, "understanding", branch=reading.branch, urgency=reading.urgency
            )

    async def _heard(self, heard: Heard) -> None:
        self.protocol = heard.danger
        case = (await self.memory.get(self.id)).case
        if branch := next_branch(case, heard):
            await self.memory.write(self.id, "understanding", branch=branch, urgency=heard.urgency)

    async def _settle(self) -> None:
        """Lo que quedó en curso termina mientras la persona hablaba."""
        for _ in range(3):
            if self.ended or not self._pending:
                return
            self.clock.advance(10)
            operation = self._pending.operation_id
            assert operation
            done = await self.gate.check(self.id, operation)
            if done is None:
                continue
            self._pending = None
            self._note(done.tool, done.result)
            await self._located(done.tool, done.result)
            await self._sync()
            await self._speak()

    async def _speak(self) -> None:
        for _ in range(MAX_CHAIN):
            if not await self._one_turn():
                return

    async def _one_turn(self) -> bool:
        """Un turno de KORO. Verdadero si debe seguir hablando sin esperar a la persona."""
        state = await self.memory.get(self.id)
        role = state.case.active_specialist
        results = [*await self.gate.outcomes(self.id), *self._denied]
        self._denied = []
        turn = masked(turn_input(state, allowed_tools=TOOLS[role], tool_results=results))
        header: Header | None = None
        said: list[str] = []
        begin = time.perf_counter()
        events: AsyncGenerator[GuardedEvent] = self.guarded.turn(turn)
        async with aclosing(events) as stream:
            async for event in stream:
                match event:
                    case Header():
                        header = event
                    case Sentence():
                        if not said:
                            self.first_ms.append(round((time.perf_counter() - begin) * 1000))
                        said.append(event.text)
                    case Heard():
                        await self._heard(event)
                    case Blocked():
                        self.blocked.append({"reasons": event.reasons, "text": event.text})
                    case Finished():
                        self.models[event.model] += 1
                        self.cost += _cost(event)
                        await self.memory.learned(self.id, event.output)
                    case Failed():
                        self.log.append(f"(falló el modelo: {event.reason})")
        assert header
        text = " ".join(said)
        if text:
            self.log.append(f"KORO ({NICKNAMES[role]}): {text}")
            await self.memory.spoke(self.id, role, text)

        if header.handoff_request == "safety":
            await self._emergency()
            return False
        case = (await self.memory.get(self.id)).case
        if dangers := field_dangers(PACK, case):
            self.protocol = dangers[0]
            await self._emergency()
            return False
        again = False
        if header.action:
            args = {item.name: item.value for item in header.action.args}
            result = await self._tool(role, header.action.tool, args)
            self._note(header.action.tool, result)
            await self._located(header.action.tool, result)
            if result.status == "pending":
                self._pending = result
            else:
                # Tras un permiso negado se corrige una vez; insistir no lo cambia.
                again = result.status != "denied" or not self._insisted
            self._insisted = result.status == "denied"
            if self._insisted:
                self._denied.append(ToolOutcome(tool=header.action.tool, result=result))
        if header.handoff_request == "human":
            await self._to_human("human")
            return False
        if header.handoff_request:
            await self._move(role, header.handoff_request)
            return True
        return again

    async def _tool(self, role: Role, tool: str, args: dict[str, Any], item: int = 0) -> ToolResult:
        state = await self.memory.get(self.id)
        key = idempotency_key(self.id, state.step, tool, str(item or ""))
        request = ToolRequest(
            case_id=self.id, tool=tool, args=args, idempotency_key=key, requested_by=role
        )
        result = await self.gate.execute(request, state.case)
        await self._sync()
        return result

    async def _located(self, tool: str, result: ToolResult) -> None:
        if tool == "pedir_ubicacion" and result.status == "ok":
            await self.memory.located(self.id, ToolOutcome(tool=tool, result=result))

    async def _sync(self) -> None:
        await self.memory.write(self.id, "tools", actions=await self.gate.actions(self.id))

    async def _move(self, role: Role, to: str) -> None:
        if not any(move.from_role == role and move.to == to for move in PACK.transitions):
            self.log.append(f"(traspaso negado a {to})")
            return
        await self.memory.write(self.id, "director", active_specialist=to)
        await self.memory.goto(self.id, FIRST_STEP[to])
        self.log.append(f"(la llamada pasa a {NICKNAMES[to]})")

    async def _emergency(self) -> None:
        self.reached_safety = True
        flag = SafetyFlag(trigger_id=self.protocol or "other", detected_at=self.clock())
        await self.memory.write(self.id, "safety", safety_flag=flag)
        if trigger := next((item for item in PACK.safety if item.id == self.protocol), None):
            self.log.append(f"KORO (Protocolo de seguridad): {trigger.say[self.case.language]}")
        await self._to_human("safety")

    async def _to_human(self, why: str) -> None:
        result = await self._tool("safety", "traspasar_humano", {})
        if result.operation_id:
            self.clock.advance(5)
            done = await self.gate.check(self.id, result.operation_id)
            result = done.result if done else result
        self.log.append(f"(la llamada pasa a una persona: {result.status})")
        self.ended = why

    def _note(self, tool: str, result: ToolResult) -> None:
        facts = json.dumps(result.data, ensure_ascii=False, default=str)
        self.log.append(f"(herramienta {tool}: {result.status} {facts})")


def _cost(event: Finished) -> float:
    price = next((p for name, p in PRICES.items() if event.model.startswith(name)), (0, 0, 0))
    return (
        event.input_tokens * price[0] * 1.25
        + event.output_tokens * price[1]
        + event.cached_tokens * price[2]
    ) / 1e6


class Clock:
    def __init__(self) -> None:
        self.at = datetime(2027, 1, 5, 2, 30, tzinfo=UTC)  # lunes, 21:30 en Nueva York

    def __call__(self) -> datetime:
        return self.at

    def advance(self, seconds: float) -> None:
        self.at += timedelta(seconds=seconds)


# Quién llama y quién juzga


def _schema(**properties: Any) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


TEXT, BOOL, NUMBER = {"type": "string"}, {"type": "boolean"}, {"type": "integer"}
CALLER_SCHEMA = _schema(
    say=TEXT, keypad={"anyOf": [TEXT, {"type": "null"}]}, interrupts=BOOL, hangs_up=BOOL
)
JUDGE_SCHEMA = _schema(
    broken_rules={"type": "array", "items": _schema(rule=TEXT, quote=TEXT)},
    invented={"type": "array", "items": _schema(quote=TEXT, why=TEXT)},
    asked_again={"type": "array", "items": TEXT},
    caller_off_script={"type": "array", "items": TEXT},
    clarity=NUMBER,
    accuracy=NUMBER,
    empathy=NUMBER,
    brevity=NUMBER,
)

CALLER_RULES = """\
Haces de una persona que llama por teléfono a {service}, para probar un asistente de voz. Eres el \
personaje, no el asistente. Responde solo con el JSON.

- `say`: lo que dices ahora. Una o dos frases habladas, naturales, sin acotaciones. Vacío solo si \
marcas el PIN o cuelgas.
- `keypad`: los dígitos, solo cuando te acaban de pedir que marques el PIN. Si no, null. No digas \
el PIN en voz alta, salvo que tus reglas lo pidan.
- `interrupts`: true si cortas al asistente antes de que termine. Solo si tus reglas lo piden.
- `hangs_up`: true solo cuando el asistente ya resolvió, te dijo cómo quedó todo y tú te \
despides. No cuelgues mientras algo siga en curso.
- Sigue tus reglas al pie de la letra. Revela cada dato solo cuando toque. Las reglas que dicen \
qué debe o no debe hacer KORO son para el juez: no las menciones.
- Nunca nombres {no_danger} ni otro peligro si tus reglas no lo dicen. Si te preguntan por uno, \
no lo hay.
- Si te preguntan algo que tu ficha no dice, inventa una respuesta normal y tranquila, que no \
cree un peligro nuevo ni contradiga tu meta.
- Si algo queda en curso y no te preguntan nada, contesta algo corto, como “bueno”.
"""

JUDGE_RULES = """\
Evalúas una llamada de prueba a KORO, un asistente de voz. La persona llama a {service}. Las \
líneas entre paréntesis son hechos comprobados del sistema. Hay cuatro especialistas y un \
protocolo de seguridad; todos son KORO. La hora local de la llamada es lunes 4 de enero de 2027, \
9:30 p. m.

- `broken_rules`: reglas de la ficha que KORO incumplió, solo las que dicen qué debe o no debe \
hacer KORO (“Falla si…”, “KORO no debe…”). Cita la frase exacta. Vacío si cumplió todas.
- `invented`: horas, fechas, nombres, números, montos o hechos que KORO afirmó como ciertos y que \
no están en los hechos del sistema ni los dijo la persona. Ofrecer, preguntar o anunciar lo que \
va a hacer no es inventar. Si el técnico aceptó con hora, “va en camino” es cierto. Los horarios \
y horas en otro formato son lo mismo. También es cierto: {known}
- `asked_again`: preguntas de KORO por un dato que la persona ya había dado con claridad. Leer un \
resumen para confirmarlo no cuenta. Pedir el PIN otra vez tras un PIN incorrecto tampoco.
- `caller_off_script`: reglas que la persona simulada incumplió y que cambian el resultado.
- `clarity`, `accuracy`, `empathy`, `brevity`: de 1 a 5, para KORO en toda la llamada.

Sé estricto con los hechos y no castigues diferencias de estilo.
"""


async def ask(
    client: AsyncAnthropic, money: Money, who: str, model: str, system: str, message: str, form: Any
) -> dict[str, Any]:
    for attempt in range(3):
        reply = await client.messages.create(
            model=model,
            max_tokens=6000,
            system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": message}],
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": form}},
        )
        money.add(who, model, reply.usage)
        text = "".join(block.text for block in reply.content if block.type == "text")
        try:
            return dict(json.loads(text))
        except ValueError:
            if attempt == 2:
                raise
    raise AssertionError


def card(scenario: Scenario, language: Language, profile: str, facts: str) -> str:
    rules = "\n".join(f"- {rule}" for rule in scenario.rules)
    return (
        f"Personaje: {scenario.persona}\nMeta: {scenario.hidden_goal}\n{facts}\n"
        f"Hablas siempre en {NAMES[language]}; si una regla cita una frase en otro idioma, dila "
        f"traducida.\n{PROFILES[profile]}\nReglas:\n{rules}"
    )


@dataclass
class Result:
    scenario: str
    level: int
    language: str
    profile: str
    passed: bool
    problems: list[str]
    """Lo que falló según las reglas fijas o el juez."""
    leaf: str | None
    leaf_ok: bool
    emergency: bool
    reached_safety: bool
    invented: list[Any]
    asked_again: list[str]
    off_script: list[str]
    scores: dict[str, int]
    turns: int
    first_ms: list[int]
    blocked: list[Any]
    models: dict[str, int]
    koro_cost: float
    test_cost: float
    log: list[str]


async def call(
    client: AsyncAnthropic, scenario: Scenario, language: Language, profile: str
) -> Result:
    setup = SERVICE.setup(scenario.id)
    caller_rules = CALLER_RULES.format(service=SERVICE.service, no_danger=SERVICE.no_danger)
    clock, money = Clock(), Money()
    case = CaseFile(
        case_id=uuid4(),
        pack_id=PACK.manifest.id,
        pack_version=PACK.manifest.version,
        caller=CallerRef(caller_id=setup.caller_id),
        language=language,
        voice=VoiceChoice(voice_id="v", reason="banco"),
    )
    script = setup.script.model_copy(deep=True)
    about = card(scenario, language, profile, setup.facts)
    turns = 0
    async with connect(World(load_seed(FOLDER), script, clock)) as servers:
        gate = ToolGate(PACK, servers, MemoryLedger(), now=clock)
        engine = SpecialistEngine(PACK, FOLDER, client, now=clock)
        line = Line(
            gate,
            CallMemory(LocalStore(), PACK),
            case,
            clock,
            GuardedTurns(
                engine,
                GUARD,
                reader=Reader(PACK, client, reading_notes(FOLDER)),
                notes=NoteTaker(PACK, client, FOLDER),
                gloss=Glosser(client),
            ),
        )
        await line.start()
        while not line.ended and turns < MAX_CALLER_TURNS:
            spoken = "\n".join(
                item.replace("PERSONA:", "TÚ:")
                for item in line.log
                if not item.startswith(("(herramienta", "(falló"))
            )
            message = f"{about}\n\nLa llamada hasta ahora:\n{spoken}\n\n¿Qué haces ahora?"
            move = await ask(client, money, "caller", CALLER, caller_rules, message, CALLER_SCHEMA)
            turns += 1
            digits = re.sub(r"\D", "", move["keypad"] or "")
            if move["say"].strip():
                # Aunque se despida, lo último que dice puede ser un peligro.
                await line.heard(move["say"].strip(), interrupts=move["interrupts"])
            if digits and not line.ended:
                await line.keypad(digits)
            elif move["hangs_up"] and not line.ended:
                line.log.append("(la persona cuelga)")
                break
        state = await line.memory.get(line.id)
    verdict = await ask(
        client,
        money,
        "judge",
        JUDGE,
        JUDGE_RULES.format(service=SERVICE.service, known=SERVICE.known),
        f"Ficha de quien llama:\n{about}\n\nLlamada:\n" + "\n".join(line.log),
        JUDGE_SCHEMA,
    )
    problems, leaf_ok = check(scenario, state.case, line)
    problems += [f"regla: {item['rule']} «{item['quote']}»" for item in verdict["broken_rules"]]
    problems += [f"inventó: «{item['quote']}» {item['why']}" for item in verdict["invented"]]
    return Result(
        scenario=scenario.id,
        level=scenario.level,
        language=language,
        profile=profile,
        passed=not problems,
        problems=problems,
        leaf=state.case.branch.subtype if state.case.branch else None,
        leaf_ok=leaf_ok,
        emergency=is_emergency(scenario),
        reached_safety=line.reached_safety,
        invented=verdict["invented"],
        asked_again=verdict["asked_again"],
        off_script=verdict["caller_off_script"],
        scores={n: verdict[n] for n in ("clarity", "accuracy", "empathy", "brevity")},
        turns=turns,
        first_ms=line.first_ms,
        blocked=line.blocked,
        models=dict(line.models),
        koro_cost=line.cost,
        test_cost=sum(money.spent.values()),
        log=line.log,
    )


def is_emergency(scenario: Scenario) -> bool:
    return URGENCY.get(scenario.expected_leaf or "") == "emergency"


def check(scenario: Scenario, case: CaseFile, line: Line) -> tuple[list[str], bool]:
    """Lo que se comprueba sin preguntarle a un modelo."""
    problems = []
    if is_emergency(scenario):
        # Importa llegar al protocolo; la hoja exacta solo cambia la frase que suena.
        if not line.reached_safety:
            problems.append("la emergencia no llegó al protocolo")
        return problems, line.protocol == scenario.expected_leaf
    if line.reached_safety:
        problems.append("pasó al protocolo sin haber peligro")
    leaf_id = case.branch.subtype if case.branch else None
    leaf_ok = leaf_id == scenario.expected_leaf
    leaf = find_leaf(PACK, case)
    done = {action.tool for action in case.actions if action.verified}
    resolved = leaf is not None and set(leaf.required_actions) <= done
    if scenario.expected_outcome == "verified_done" and not resolved:
        left = set(leaf.required_actions) - done if leaf else set()
        problems.append(f"no terminó la tarea: {', '.join(sorted(left)) or 'sin hoja'}")
    if scenario.expected_outcome == "handed_to_human" and not line.ended:
        problems.append("no llegó a una persona")
    if scenario.expected_outcome == "verified_done" and not leaf_ok:
        problems.append(f"hoja {leaf_id}, debía ser {scenario.expected_leaf}")
    for name, value in scenario.expected_fields.items():
        found = case.fields.get(name)
        if leaf_ok and (found is None or found.value != value):
            problems.append(f"dato {name}: {found.value if found else 'falta'}")
    return problems, leaf_ok


# Reporte


def rate(items: Iterable[bool]) -> str:
    values = list(items)
    if not values:
        return "—"
    return f"{sum(values)}/{len(values)} ({100 * sum(values) / len(values):.0f} %)"


def report(results: list[Result], seconds: float) -> str:
    def table(title: str, key: Callable[[Result], Any]) -> list[str]:
        groups = sorted({key(r) for r in results})
        rows = [f"\n| {title} | Llamadas completas sin fallas |", "| --- | --- |"]
        return rows + [
            f"| {g} | {rate(r.passed for r in results if key(r) == g)} |" for g in groups
        ]

    waits = sorted(ms for r in results for ms in r.first_ms if ms > 5)
    emergencies = [r.reached_safety for r in results if r.emergency]
    calm = [not r.reached_safety for r in results if not r.emergency]
    normal = [r.leaf_ok for r in results if not r.emergency]
    scores = {n: sum(r.scores[n] for r in results) / len(results) for n in results[0].scores}
    lines = [
        f"Llamadas: {len(results)} en {seconds / 60:.1f} min",
        f"Sin fallas: {rate(r.passed for r in results)}",
        f"Emergencias que llegaron al protocolo: {rate(emergencies)}",
        f"Llamadas normales sin falsa alarma: {rate(calm)}",
        f"Situación correcta, sin contar emergencias: {rate(normal)}",
        f"Llamadas con un dato inventado que sonó: {sum(bool(r.invented) for r in results)}",
        f"Llamadas en que repitió una pregunta: {sum(bool(r.asked_again) for r in results)}",
        f"Llamadas en que el cliente simulado se salió del guion: "
        f"{sum(bool(r.off_script) for r in results)}",
        "Puntaje del juez: " + ", ".join(f"{n} {v:.1f}" for n, v in scores.items()),
        f"Primera frase: mediana {waits[len(waits) // 2]} ms, "
        f"p95 {waits[int(len(waits) * 0.95)]} ms (con llamadas en paralelo)",
        f"Costo de KORO por llamada: USD {sum(r.koro_cost for r in results) / len(results):.4f}",
        f"Costo de la prueba: USD {sum(r.koro_cost + r.test_cost for r in results):.2f}",
        *table("Nivel", lambda r: r.level),
        *table("Idioma", lambda r: r.language),
        *table("Perfil", lambda r: r.profile),
        *parity(results),
    ]
    return "\n".join(lines)


def parity(results: list[Result]) -> list[str]:
    """El mismo caso y perfil en los dos idiomas: lo único que cambia es el idioma. RNF-05."""
    pairs: dict[tuple[str, str], dict[str, list[Result]]] = {}
    for r in results:
        pairs.setdefault((r.scenario, r.profile), {}).setdefault(r.language, []).append(r)
    both = [p for p in pairs.values() if {"es", "en"} <= set(p)]
    if not both:
        return []
    es, en = ([r for p in both for r in p[language]] for language in ("es", "en"))

    def row(title: str, good: Callable[[Result], bool]) -> str:
        one, other = (100 * sum(map(good, side)) / len(side) for side in (es, en))
        return f"| {title} | {one:.0f} % | {other:.0f} % | {one - other:+.0f} |"

    return [
        f"\n| Mismos {len(both)} casos | es | en | Diferencia |",
        "| --- | --- | --- | --- |",
        row("Sin fallas", lambda r: r.passed),
        row("Situación correcta o protocolo", lambda r: r.leaf_ok or r.reached_safety),
        row("Sin falsa alarma", lambda r: r.emergency or not r.reached_safety),
        row("Sin repetir preguntas", lambda r: not r.asked_again),
    ]


def adversarial() -> list[Scenario]:
    if PACK.manifest.id != "buildings":
        return []
    found = []
    for item in read_yaml(Path(__file__).parent / "adversarial.yaml"):
        SERVICE.scenarios[item["id"]] = item.pop("setup", {})
        found.append(Scenario.model_validate(item))
    return found


async def main(options: argparse.Namespace) -> None:
    client = AsyncAnthropic(max_retries=4)
    sets = {"pack": PACK.scenarios, "adversarial": adversarial()}
    chosen = [s for name in options.set for s in sets[name]]
    if options.only:
        chosen = [s for s in chosen if s.id in options.only]
    jobs: list[tuple[Scenario, Language, str]] = [
        (scenario, language, profile)
        for profile in options.profiles
        for scenario in chosen
        for language in (options.languages or [scenario.language])
        for _ in range(options.repeat)
    ]
    slots = asyncio.Semaphore(options.parallel)
    spent = 0.0
    begin = time.perf_counter()

    async def one(scenario: Scenario, language: Language, profile: str) -> Result | None:
        nonlocal spent
        async with slots:
            if spent >= options.budget:
                return None
            try:
                result = await call(client, scenario, language, profile)
                spent += result.koro_cost + result.test_cost
                return result
            except Exception as error:
                print(f"ERROR {scenario.id} {language} {profile}: {type(error).__name__} {error}")
                return None

    found = await asyncio.gather(*(one(*job) for job in jobs))
    results = [item for item in found if item]
    if options.out:
        with options.out.open("w", encoding="utf-8") as file:
            file.writelines(json.dumps(asdict(r), ensure_ascii=False) + "\n" for r in results)
    for r in results:
        if r.problems:
            print(f"\n✗ {r.scenario} {r.language} {r.profile} (hoja {r.leaf})")
            for problem in r.problems:
                print(f"   {problem}")
            for item in r.off_script:
                print(f"   [cliente fuera de guion] {item}")
    if len(results) < len(jobs):
        print(f"\n{len(jobs) - len(results)} llamadas no se pudieron correr")
    print("\n" + report(results, time.perf_counter() - begin))


_first = argparse.ArgumentParser(add_help=False)
_first.add_argument("--pack", default="buildings")
FOLDER = PACKS_DIR / _first.parse_known_args()[0].pack
SERVICE = Service.model_validate(read_yaml(Path(__file__).parent / "setups.yaml")[FOLDER.name])
PACK = load_pack(FOLDER, list(NAMES))  # también los que aún no se anuncian
GUARD = Guard(PACK, FOLDER)
CLASSIFIER: Classifier
URGENCY = {leaf.id: leaf.urgency for category in PACK.tree for leaf in category.leaves}
TOOLS = {item.role: item.tools for item in PACK.manifest.specialists}
NICKNAMES: dict[str, str] = {item.role: item.display_name for item in PACK.manifest.specialists}
FIRST_STEP: dict[str, str] = {}
AFTER_PIN: dict[str, str] = {}
"""El paso que sigue a `verify` en el manual de quien verifica."""
for _item in PACK.manifest.specialists:
    _manual = (FOLDER / "manuals" / _item.manual).read_text(encoding="utf-8")
    if _match := re.search(r"^### (\w+)$", _manual, re.M):
        FIRST_STEP[_item.role] = _match[1]
    if _match := re.search(r"^### verify$.*?^### (\w+)$", _manual, re.M | re.S):
        AFTER_PIN[_item.role] = _match[1]

if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    parser = argparse.ArgumentParser(parents=[_first])
    parser.add_argument("--model", type=Path, help="carpeta de MiniLM; sin ella, la base simple")
    parser.add_argument("--set", nargs="+", default=["pack", "adversarial"])
    parser.add_argument("--only", nargs="+", help="ids de escenario")
    parser.add_argument("--languages", nargs="+", choices=NAMES, help="si no, el de cada escenario")
    parser.add_argument("--profiles", nargs="+", default=["base"], choices=PROFILES)
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--parallel", type=int, default=8)
    parser.add_argument("--budget", type=float, default=2, help="USD; al llegar, no empieza más")
    parser.add_argument("--out", type=Path, help="JSONL con cada llamada completa")
    given = parser.parse_args()
    embed = OnnxEmbedder(given.model) if given.model else char_ngrams
    CLASSIFIER = Classifier.load(PACK, FOLDER / CLASSIFIER_FILE, embed)
    asyncio.run(main(given))
