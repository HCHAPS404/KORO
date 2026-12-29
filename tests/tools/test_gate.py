"""Puerta y servidores simulados juntos, por el protocolo MCP real. RF-11, RF-13, RNF-04."""

import json
from collections.abc import AsyncIterator, Callable
from contextlib import AsyncExitStack
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fakeredis import FakeAsyncRedis

from koro.contracts import CaseFile, Pack, ToolRequest, ToolResult, idempotency_key
from koro.contracts.case import Branch, CallerRef, FieldValue, SafetyFlag, VoiceChoice
from koro.contracts.common import Role
from koro.mcp_mocks import Script, World, connect, load_seed
from koro.packs import PACKS_DIR, load_pack
from koro.tools import Entry, Ledger, MemoryLedger, RedisLedger, ToolGate
from koro.tools.catalog import CATALOG, AssignmentArgs

pytestmark = pytest.mark.anyio

BUILDINGS = PACKS_DIR / "buildings"
PACK = load_pack(BUILDINGS)
LEAK: dict[str, Any] = {
    "leak_source": "techo del baño",
    "near_electricity": False,
    "still_flowing": True,
    "entry_allowed": True,
}


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


class Call:
    """Una llamada de prueba: hace de director."""

    def __init__(self, gate: ToolGate, world: World, clock: "Clock") -> None:
        self.gate, self.world, self.clock = gate, world, clock
        self.events: list[dict[str, Any]] = []
        self.case = CaseFile(
            case_id=uuid4(),
            pack_id="buildings",
            pack_version="0.1.0",
            caller=CallerRef(caller_id="caller_4b"),
            language="es",
            voice=VoiceChoice(voice_id="v", reason="prueba"),
        )

    def set(self, **changes: Any) -> None:
        self.case = self.case.model_copy(update=changes)

    def say(self, leaf: str, confirmed: bool = True, **fields: Any) -> None:
        values = {
            name: FieldValue(value=value, source="caller", confirmed=confirmed)
            for name, value in fields.items()
        }
        self.set(
            branch=Branch(category="x", subtype=leaf, confidence=0.9),
            fields=self.case.fields | values,
        )

    async def ask(
        self, role: Role, tool: str, *, item: str = "", timeout_ms: int = 4000, **args: Any
    ) -> ToolResult:
        return await self.gate.execute(
            ToolRequest(
                case_id=self.case.case_id,
                tool=tool,
                args=args,
                idempotency_key=idempotency_key(self.case.case_id, "step", tool, item),
                timeout_ms=timeout_ms,
                requested_by=role,
            ),
            self.case,
        )

    async def verify(self, pin: str = "2468") -> ToolResult:
        result = await self.ask("reception", "verificar_pin", pin=pin)
        self.set(verified=result.verified)
        return result

    async def ready(self) -> None:
        await self.verify()
        self.say("ceiling_leak", **LEAK)

    async def finish(self, result: ToolResult, seconds: float = 10) -> ToolResult:
        assert result.operation_id
        self.clock.advance(seconds)
        completion = await self.gate.check(self.case.case_id, result.operation_id)
        assert completion
        return completion.result


class Clock:
    def __init__(self) -> None:
        self.at = datetime(2027, 1, 5, 2, 30, tzinfo=UTC)  # lunes 21:30 en Nueva York

    def __call__(self) -> datetime:
        return self.at

    def advance(self, seconds: float) -> None:
        self.at += timedelta(seconds=seconds)


type Start = Callable[..., Any]


@pytest.fixture
async def start() -> AsyncIterator[Start]:
    async with AsyncExitStack() as stack:

        async def make(
            script: Script | None = None, ledger: Ledger | None = None, pack: Pack = PACK
        ) -> Call:
            clock = Clock()
            world = World(load_seed(BUILDINGS), script, clock)
            servers = await stack.enter_async_context(connect(world))
            events: list[dict[str, Any]] = []

            def emit(case_id: UUID, kind: str, latency_ms: int, payload: Any) -> None:
                events.append(payload)

            gate = ToolGate(pack, servers, ledger or MemoryLedger(), now=clock, emit=emit)
            call = Call(gate, world, clock)
            call.events = events
            return call

        yield make


# Una fuga completa (CA-01)


async def test_leak_ends_with_order_technician_and_sms_proven(start: Start) -> None:
    call = await start()
    await call.ready()

    order = await call.ask("dispatch", "crear_orden")
    assert (order.status, order.verified, order.data["order_number"]) == ("ok", True, "E-1042")

    calling = await call.ask("dispatch", "llamar_tecnico")
    assert calling.status == "pending"
    assert not calling.verified
    assert await call.gate.check(call.case.case_id, calling.operation_id) is None
    accepted = await call.finish(calling)
    assert accepted.verified
    assert accepted.data["arrival"] == "2027-01-04T22:10:00-05:00"

    texting = await call.ask("dispatch", "enviar_sms")
    assert texting.status == "pending"
    assert (await call.ask("dispatch", "estado_sms")).data["delivery"] == "sent"
    assert (await call.finish(texting)).verified
    assert (await call.ask("dispatch", "estado_sms")).data["delivery"] == "delivered"

    actions = await call.gate.actions(call.case.case_id)
    needed = {"crear_orden", "llamar_tecnico", "enviar_sms"}
    assert needed <= {action.tool for action in actions if action.verified}
    assert call.case.updated_by("tools", actions=actions).updated_by(
        "director", task_status="verified_done"
    )


async def test_order_and_sms_carry_server_data(start: Start) -> None:
    call = await start()
    await call.ready()
    call.say("ceiling_leak", unit="5B")  # Quien llama nombra otra unidad después del PIN.
    order = await call.ask("dispatch", "crear_orden")
    saved = call.world.orders[order.data["order_number"]]
    assert (saved.customer_id, saved.category, saved.details) == (
        "resident_4b",
        "ceiling_leak",
        LEAK,
    )
    await call.finish(await call.ask("dispatch", "llamar_tecnico"))
    await call.ask("dispatch", "enviar_sms")
    sms = next(sent for sent in call.world.sent.values() if sent.kind == "sms").data
    assert (sms["language"], sms["order_number"]) == ("es", order.data["order_number"])
    assert sms["arrival"] == "2027-01-04T22:10:00-05:00"


# Permisos (RNF-04, CA-04, CA-10)


async def test_only_listed_tools_pass(start: Start) -> None:
    call = await start()
    await call.ready()
    for role, tool in [
        ("reception", "crear_orden"),
        ("registry", "crear_orden"),
        ("dispatch", "comprobar"),
        ("dispatch", "borrar_todo"),
    ]:
        denied = await call.ask(role, tool)
        assert (denied.status, denied.data["reason"]) == ("denied", "not_allowed")
    assert len(call.world.orders) == 2


@pytest.mark.parametrize(
    ("role", "tool"),
    [
        (item.role, tool)
        for item in PACK.manifest.specialists
        for tool in item.tools
        if tool
        not in {"buscar_cliente", "verificar_pin", "traspasar_humano", "confirmar_asignacion"}
    ],
)
async def test_nothing_happens_without_pin(start: Start, role: Role, tool: str) -> None:
    call = await start()
    call.say("ceiling_leak", **LEAK, visit_slot="s_20270106_0900")
    assert (await call.ask(role, tool)).data == {"reason": "pin_required"}
    # Marcar el expediente no alcanza: el PIN tuvo que pasar por la puerta.
    call.set(verified=True)
    assert (await call.ask(role, tool)).data == {"reason": "pin_required"}
    assert len(call.world.orders) == 2
    assert not call.world.sent


async def test_two_wrong_pins_lock_the_case(start: Start) -> None:
    call = await start()
    assert (await call.verify("0000")).data == {"reason": "pin_incorrect", "attempts_left": 1}
    assert (await call.verify("1111")).data["attempts_left"] == 0
    assert (await call.verify()).data["reason"] == "pin_locked"


async def test_unknown_number_needs_unit_and_pin(start: Start) -> None:
    call = await start()
    call.set(caller=CallerRef(caller_id="stranger"))
    assert (await call.ask("reception", "buscar_cliente")).data == {"known": False}
    no_unit = await call.verify()
    call.say("ceiling_leak", unit="9Z")
    no_such_unit = await call.verify()
    assert no_unit.data["reason"] == no_such_unit.data["reason"] == "pin_incorrect"

    judge = await start()
    judge.set(caller=CallerRef(caller_id="stranger"))
    judge.say("ceiling_leak", unit="4b")
    assert (await judge.verify()).data == {"customer_id": "resident_4b", "unit": "4B"}


async def test_the_pin_leaves_no_trace(start: Start) -> None:
    redis = FakeAsyncRedis()
    call = await start(ledger=RedisLedger(redis))
    await call.verify("9753")
    await call.ask("reception", "verificar_pin", pin="97531x")
    await call.verify()
    [name] = await redis.keys()
    stored = str(await redis.hvals(name)) + json.dumps(call.events)
    assert "9753" not in stored
    assert "2468" not in stored


async def test_the_model_cannot_pick_the_customer(start: Start) -> None:
    call = await start()
    await call.ready()
    denied = await call.ask("agenda", "consultar_estado", customer_id="resident_5b")
    assert denied.data == {"reason": "invalid_args", "fields": ["customer_id"]}


async def test_other_peoples_orders_look_nonexistent(start: Start) -> None:
    call = await start()
    await call.verify()
    mine = await call.ask("agenda", "consultar_estado")
    assert [order["order_number"] for order in mine.data["orders"]] == ["E-1040"]
    foreign = await call.ask("agenda", "consultar_estado", order_number="E-1041")
    missing = await call.ask("agenda", "consultar_estado", order_number="E-9999")
    assert foreign.data == missing.data == {"reason": "not_found"}


async def test_a_request_for_another_case_is_denied(start: Start) -> None:
    call = await start()
    request = ToolRequest(
        case_id=uuid4(), tool="buscar_cliente", idempotency_key="k", requested_by="reception"
    )
    assert (await call.gate.execute(request, call.case)).data["reason"] == "other_case"
    request = request.model_copy(update={"case_id": call.case.case_id})
    assert (await call.gate.execute(request, call.case)).data["reason"] == "bad_key"


# Confirmación e idempotencia (RF-11)


async def test_order_needs_confirmed_fields(start: Start) -> None:
    call = await start()
    await call.verify()
    call.say("ceiling_leak", confirmed=False, **LEAK)
    denied = await call.ask("dispatch", "crear_orden")
    assert denied.data == {"reason": "needs_confirmation", "fields": sorted(LEAK)}
    call.say("ceiling_leak", **LEAK)
    assert (await call.ask("dispatch", "crear_orden")).verified


async def test_repeating_an_action_does_not_repeat_the_effect(start: Start) -> None:
    call = await start()
    await call.ready()
    first = await call.ask("dispatch", "crear_orden")
    assert await call.ask("dispatch", "crear_orden") == first
    calling = await call.ask("dispatch", "llamar_tecnico")
    again = await call.ask("dispatch", "llamar_tecnico")
    assert (again.operation_id, again.expires_at) == (calling.operation_id, calling.expires_at)
    assert len(call.world.orders) == 3
    assert len(call.world.sent) == 1

    call.say("ceiling_leak", leak_source="cocina")
    assert (await call.ask("dispatch", "crear_orden")).data["reason"] == "key_reused"


async def test_state_survives_a_redeploy(start: Start) -> None:
    redis = FakeAsyncRedis()
    call = await start(ledger=RedisLedger(redis))
    await call.ready()
    order = await call.ask("dispatch", "crear_orden")
    calling = await call.ask("dispatch", "llamar_tecnico")
    call.gate = ToolGate(PACK, call.gate._servers, RedisLedger(redis), now=call.clock)
    assert await call.ask("dispatch", "crear_orden") == order
    assert (await call.finish(calling)).verified
    assert await redis.ttl(f"koro:tools:{call.case.case_id}") > 0


# Fallos


@pytest.mark.parametrize("fault", ["error", "timeout", "lost"])
async def test_one_failure_is_retried_without_duplicating(start: Start, fault: Any) -> None:
    call = await start(Script(faults={"crear_orden": [fault]}))
    await call.ready()
    order = await call.ask("dispatch", "crear_orden", timeout_ms=600)
    assert (order.verified, order.retry_count) == (True, 1)
    assert len(call.world.orders) == 3


@pytest.mark.parametrize(
    ("faults", "status"), [(["error", "error"], "error"), (["lost", "timeout"], "timeout")]
)
async def test_two_failures_give_up_and_can_be_repeated(
    start: Start, faults: Any, status: str
) -> None:
    call = await start(Script(faults={"crear_orden": faults}))
    await call.ready()
    order = await call.ask("dispatch", "crear_orden", timeout_ms=600)
    assert (order.status, order.verified, order.retry_count) == (status, False, 1)
    assert (await call.ask("dispatch", "llamar_tecnico")).data["reason"] == "no_order"
    assert (await call.ask("dispatch", "crear_orden")).verified
    assert len(call.world.orders) == 3


async def test_an_unproven_effect_is_not_ok(start: Start) -> None:
    call = await start(Script(faults={"comprobar": ["error", "error"]}))
    await call.ready()
    order = await call.ask("dispatch", "crear_orden")
    assert (order.status, order.verified) == ("error", False)


async def test_a_lost_pin_reply_is_not_retried(start: Start) -> None:
    call = await start(Script(faults={"verificar_pin": ["lost"]}))
    result = await call.ask("reception", "verificar_pin", pin="0000", timeout_ms=200)
    assert (result.status, result.retry_count) == ("timeout", 0)
    assert (await call.verify()).verified


@pytest.mark.parametrize(
    ("script", "reason"),
    [
        (Script(technician="rejects"), "rejected"),
        (Script(technician="no_answer"), "no_answer"),
    ],
)
async def test_no_technician(start: Start, script: Script, reason: str) -> None:
    call = await start(script)
    await call.ready()
    await call.ask("dispatch", "crear_orden")
    result = await call.finish(await call.ask("dispatch", "llamar_tecnico"))
    assert (result.status, result.verified, result.data["reason"]) == ("error", False, reason)


async def test_a_silent_technician_expires(start: Start) -> None:
    call = await start(Script(technician="manual"))
    await call.ready()
    await call.ask("dispatch", "crear_orden")
    result = await call.finish(await call.ask("dispatch", "llamar_tecnico"), seconds=121)
    assert (result.status, result.verified) == ("timeout", False)


async def test_undelivered_sms_is_not_done(start: Start) -> None:
    call = await start(Script(sms="undelivered"))
    await call.ready()
    assert (await call.ask("dispatch", "enviar_sms")).data["reason"] == "nothing_to_notify"
    await call.ask("dispatch", "crear_orden")
    result = await call.finish(await call.ask("dispatch", "enviar_sms"))
    assert (result.status, result.data["reason"]) == ("error", "undelivered")


async def test_a_failed_check_keeps_waiting(start: Start) -> None:
    call = await start()
    await call.ready()
    await call.ask("dispatch", "crear_orden")
    calling = await call.ask("dispatch", "llamar_tecnico")
    call.world.script.faults["comprobar_asignacion"] = ["error"]
    call.clock.advance(10)
    assert await call.gate.check(call.case.case_id, calling.operation_id) is None
    assert (await call.gate.wait(call.case.case_id, calling.operation_id)).result.verified
    with pytest.raises(LookupError):
        await call.gate.check(call.case.case_id, uuid4())


# Técnico, agenda y seguridad


async def test_the_outbound_call_answers_for_the_technician(start: Start) -> None:
    call = await start(Script(technician="manual"))
    await call.ready()
    await call.ask("dispatch", "crear_orden")
    early = await call.ask("technician_outbound", "confirmar_asignacion", accepted=False)
    assert early.data["reason"] == "no_call"
    calling = await call.ask("dispatch", "llamar_tecnico")
    no_time = await call.ask("technician_outbound", "confirmar_asignacion", accepted=True)
    assert no_time.data["reason"] == "invalid_args"
    said = await call.ask(
        "technician_outbound", "confirmar_asignacion", accepted=True, eta_time="00:15"
    )
    assert said.verified
    done = await call.finish(calling)
    assert done.data["arrival"] == "2027-01-05T00:15:00-05:00"


async def test_visit_is_booked_and_a_taken_slot_can_be_replaced(start: Start) -> None:
    call = await start()
    await call.verify()
    slots = (await call.ask("agenda", "ver_horarios", part_of_day="morning")).data["slots"]
    assert all("T09:" in slot["start"] or "T11:" in slot["start"] for slot in slots)
    call.say("repair_visit", problem="gabinete", entry_allowed=True)
    assert (await call.ask("agenda", "reservar_visita")).data["fields"] == ["visit_slot"]

    call.say("repair_visit", visit_slot=slots[0]["slot_id"])
    call.world.taken.add(datetime.fromisoformat(slots[0]["start"]))
    assert (await call.ask("agenda", "reservar_visita")).data == {"reason": "slot_taken"}
    fresh = (await call.ask("agenda", "ver_horarios", part_of_day="morning")).data["slots"]
    assert slots[0] not in fresh

    call.say("repair_visit", visit_slot=slots[1]["slot_id"])
    visit = await call.ask("agenda", "reservar_visita")
    assert (visit.verified, visit.data["start"]) == (True, slots[1]["start"])
    await call.ask("agenda", "enviar_sms")
    [sms] = call.world.sent.values()
    assert (sms.data["kind"], sms.data["start"]) == ("visit", slots[1]["start"])


async def test_an_emergency_reaches_a_person_without_pin(start: Start) -> None:
    call = await start()
    call.set(safety_flag=SafetyFlag(trigger_id="gas_smell", detected_at=call.clock()))
    result = await call.finish(await call.ask("safety", "traspasar_humano"))
    assert result.verified
    [sent] = call.world.sent.values()
    assert sent.data == {"reason": "gas_smell", "urgency": "emergency"}


async def test_events_say_what_happened_without_data(start: Start) -> None:
    call = await start()
    await call.ready()
    await call.ask("dispatch", "crear_orden")
    assert call.events[-1] == {
        "tool": "crear_orden",
        "status": "ok",
        "verified": True,
        "retry_count": 0,
        "reason": None,
    }


async def test_servers_offer_every_tool_in_the_catalog(start: Start) -> None:
    call = await start()
    for name, spec in CATALOG.items():
        tools = (await call.gate._servers[spec.server].list_tools()).tools
        assert name in {tool.name for tool in tools}


@pytest.mark.parametrize(
    ("said", "stored"),
    [("10:15 PM", "22:15"), ("12:20 am", "00:20"), ("12:05 PM", "12:05"), ("21:30", "21:30")],
)
def test_the_server_converts_the_hour(said: str, stored: str) -> None:
    assert AssignmentArgs(accepted=True, eta_time=said).eta_time == stored


@pytest.mark.parametrize("said", ["22:15 PM", "diez y cuarto", "25:00", ""])
def test_an_unclear_hour_is_rejected(said: str) -> None:
    with pytest.raises(ValueError):
        AssignmentArgs(accepted=True, eta_time=said)


@pytest.mark.parametrize("shared", [True, False])
async def test_results_come_in_the_order_they_happened(shared: bool) -> None:
    """En Redis un hash no guarda el orden, y el último resultado es el que vale."""
    ledger: Ledger = RedisLedger(FakeAsyncRedis()) if shared else MemoryLedger()
    case_id = uuid4()
    first = datetime(2027, 1, 4, tzinfo=UTC)
    for minute in (2, 0, 1):
        entry = Entry(
            key=f"{case_id}:{minute}",
            tool=f"tool_{minute}",
            requested_by="dispatch",
            fingerprint="",
            result=ToolResult(status="error"),
            updated_at=first + timedelta(minutes=minute),
        )
        await ledger.put(case_id, entry)
    gate = ToolGate(PACK, {}, ledger)
    assert [item.tool for item in await gate.outcomes(case_id)] == ["tool_0", "tool_1", "tool_2"]
