"""Servicios públicos: casos con y sin PIN, cuadrillas y cuentas. RF-02, RF-08, RF-11, RNF-08."""

from collections.abc import AsyncIterator
from contextlib import AsyncExitStack
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest

from koro.contracts import (
    Branch,
    CallerRef,
    CaseFile,
    FieldUpdate,
    ToolRequest,
    ToolResult,
    TurnInput,
    Utterance,
    VoiceChoice,
    idempotency_key,
)
from koro.contracts.case import FieldValue
from koro.contracts.common import Language, Role
from koro.guard import Guard
from koro.guard.claims import Evidence, unproven
from koro.guard.facts import in_digits, mentions
from koro.mcp_mocks import Script, World, connect, load_seed
from koro.memory.fields import merge
from koro.packs import PACKS_DIR, PackError, load_pack, safety_triggers
from koro.specialists import Header
from koro.specialists.prompt import actions_left, build_turn, reception_next
from koro.tools import MemoryLedger, ToolGate

FOLDER = PACKS_DIR / "utilities"
PACK = load_pack(FOLDER)
NOW = datetime(2027, 1, 5, 2, 30, tzinfo=UTC)
LEAK: dict[str, Any] = {
    "street_sinking": False,
    "location": "Calle Olmo 12",
    "problem": "brota agua",
}

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def case(
    leaf: str | None, *, caller: str = "caller_l310", verified: bool = False, **fields: Any
) -> CaseFile:
    return CaseFile(
        case_id=uuid4(),
        pack_id="utilities",
        pack_version="0.1.0",
        caller=CallerRef(caller_id=caller),
        language="es",
        voice=VoiceChoice(voice_id="v", reason="prueba"),
        verified=verified,
        branch=Branch(category="x", subtype=leaf, confidence=0.9) if leaf else None,
        fields={
            name: FieldValue(value=value, source="caller", confirmed=True)
            for name, value in fields.items()
        },
    )


class Desk:
    def __init__(self, gate: ToolGate, world: World) -> None:
        self.gate, self.world, self.at = gate, world, NOW

    async def ask(self, about: CaseFile, tool: str, role: Role = "registry", **args: Any) -> Any:
        result: ToolResult = await self.gate.execute(
            ToolRequest(
                case_id=about.case_id,
                tool=tool,
                args=args,
                idempotency_key=idempotency_key(about.case_id, "step", tool, ""),
                requested_by=role,
            ),
            about,
        )
        return result

    async def finish(self, about: CaseFile, result: ToolResult) -> ToolResult:
        self.at += timedelta(seconds=10)
        assert result.operation_id
        done = await self.gate.check(about.case_id, result.operation_id)
        assert done
        return done.result


@pytest.fixture
async def desk() -> AsyncIterator[Desk]:
    async with AsyncExitStack() as stack:
        world = World(load_seed(FOLDER), Script(), lambda: found.at)
        servers = await stack.enter_async_context(connect(world))
        found = Desk(ToolGate(PACK, servers, MemoryLedger(), now=lambda: found.at), world)
        yield found


async def test_a_street_leak_gets_a_crew_without_pin(desk: Desk) -> None:
    about = case("water_leak", caller="caller_unknown", **LEAK)
    assert (await desk.ask(about, "llamar_tecnico")).data == {"reason": "no_order"}
    assert (await desk.ask(about, "crear_reporte")).data["report_number"] == "S-7052"
    crew = await desk.finish(about, await desk.ask(about, "llamar_tecnico"))
    assert crew.verified and crew.data["status"] == "assigned" and crew.data["arrival"]
    await desk.finish(about, await desk.ask(about, "enviar_sms"))
    sms = next(item for item in desk.world.sent.values() if item.kind == "sms")
    assert (sms.data["order_number"], sms.data["arrival"]) == ("S-7052", crew.data["arrival"])


async def test_an_outage_never_sends_a_crew(desk: Desk) -> None:
    fields: dict[str, Any] = {
        "medical_need": False,
        "wires_down": False,
        "neighbors": "tampoco tienen",
    }
    about = case("power_outage", location="Calle Olmo 12", **fields)
    assert (await desk.ask(about, "crear_reporte")).status == "ok"
    assert (await desk.ask(about, "llamar_tecnico")).data == {"reason": "not_for_this_case"}
    offered = build_turn(PACK, turn(about, "Sí", role="registry"), NOW)
    assert "llamar_tecnico" not in offered
    # Un SMS que no se mandó no tiene estado.
    assert "estado_sms" not in offered


@pytest.mark.parametrize(
    ("said", "kept"),
    [
        ("Honestly, no clue! It's bubbling up near the curb.", False),
        ("It's by the corner with the blue mailbox.", False),
        ("No sé, la verdad.", False),
        ("Nope, solid as a rock.", True),
        ("No, está firme.", True),
    ],
)
def test_no_danger_is_only_noted_if_denied(said: str, kept: bool) -> None:
    """Una calle hundida se quedó sin protocolo porque el modelo anotó `false` sin preguntar."""
    heard = [Utterance(speaker="caller", text=said, language="en")]
    update = FieldUpdate(name="street_sinking", value=False, confirmed=False)
    assert ("street_sinking" in merge(PACK, case("water_leak"), [update], heard)) == kept


def test_a_plain_answer_to_the_danger_question_counts() -> None:
    update = FieldUpdate(name="street_sinking", value=False, confirmed=False)
    for answer, kept in (("It's just water, dear.", True), ("I'm not sure.", False)):
        heard = [
            Utterance(speaker="koro", text="Is the pavement sinking?", language="en"),
            Utterance(speaker="caller", text=answer, language="en"),
        ]
        fields = merge(PACK, case("water_leak"), [update], heard)
        assert ("street_sinking" in fields) == kept


def test_the_address_just_given_can_be_repeated() -> None:
    guard = Guard(PACK, FOLDER)
    header = Header(0.9, None, None, "m")
    given = turn(case("no_water"), "Avenida Robles 88", role="registry")
    assert guard.review(given, header, NOW).sentence("Anotado, Avenida Robles 88.").ok
    moved = turn(case("no_water"), "Avenida Robles 88", "Perdón, es la 14", role="registry")
    assert not guard.review(moved, header, NOW).sentence("Anotado, Avenida Robles 88.").ok


async def test_no_crew_is_told_as_it_is(desk: Desk) -> None:
    desk.world.script.technician = "rejects"
    about = case("water_leak", **LEAK)
    await desk.ask(about, "crear_reporte")
    crew = await desk.finish(about, await desk.ask(about, "llamar_tecnico"))
    assert (crew.status, crew.data["reason"]) == ("error", "rejected")


async def test_the_account_needs_the_pin(desk: Desk) -> None:
    about = case("billing_question")
    assert (await desk.ask(about, "consultar_cuenta", "agenda")).data == {"reason": "pin_required"}
    # Que el expediente diga “verificado” no basta: el PIN tuvo que pasar por la puerta.
    forged = about.model_copy(update={"verified": True})
    assert (await desk.ask(forged, "consultar_cuenta", "agenda")).status == "denied"
    assert (await desk.ask(about, "verificar_pin", "agenda", pin="2468")).verified
    data = (await desk.ask(forged, "consultar_cuenta", "agenda")).data
    assert data["last_bill_is_higher_by_dollars"] == "22.70"
    assert (data["service"], data["overdue"], data["last_reading"]) == (
        "active",
        False,
        "estimated",
    )
    assert data["due_date"].startswith("2027-01-14")


async def test_only_accounts_reads_the_account(desk: Desk) -> None:
    about = case("billing_question")
    assert (await desk.ask(about, "consultar_cuenta")).data == {"reason": "not_allowed"}


def turn(about: CaseFile, *said: str, role: Role = "reception", **results: Any) -> TurnInput:
    return TurnInput.model_validate(
        {
            "specialist": role,
            "case": about,
            "manual_step": "understand",
            "recent_turns": [Utterance(speaker="caller", text=t, language="es") for t in said],
            "allowed_tools": next(s.tools for s in PACK.manifest.specialists if s.role == role),
            "tool_results": [
                {"tool": tool, "result": {"status": "ok", "verified": True, "data": data}}
                for tool, data in results.items()
            ],
        }
    )


def test_reception_never_asks_the_pin() -> None:
    bill = turn(case("billing_question"), "Mi factura subió")
    assert "`agenda`" in (reception_next(PACK, bill) or "")
    written = build_turn(PACK, bill, NOW)
    assert "Julia (`agenda`)" in written and "antes_de_traspasar" not in written
    header = Header(0.9, "agenda", None, "m")
    assert Guard(PACK, FOLDER).review(bill, header, NOW).header() == ()
    outage = reception_next(PACK, turn(case("power_outage"), "Se fue la luz"))
    assert outage and "medical_need" in outage


def test_accounts_checks_who_is_calling_first() -> None:
    about = case("billing_question")
    first = turn(about, "Sí", role="agenda")
    assert actions_left(PACK, first) == []
    written = build_turn(PACK, first, NOW)
    assert "pide `buscar_cliente`" in written and "consultar_cuenta" not in written
    known = build_turn(PACK, turn(about, "Sí", role="agenda", buscar_cliente={"known": True}), NOW)
    assert "pide marcar el PIN" in known
    stranger = turn(about, "Sí", role="agenda", buscar_cliente={"known": False})
    assert "`account_number`" in build_turn(PACK, stranger, NOW)
    verified = turn(case("billing_question", verified=True), "Sí", role="agenda")
    assert actions_left(PACK, verified) == ["consultar_cuenta"]


def test_an_outage_that_is_a_cut_goes_to_accounts() -> None:
    """La llamada ya está en Reportes y resulta que pide PIN."""
    written = build_turn(PACK, turn(case("service_cut"), "Me cortaron", role="registry"), NOW)
    assert "este caso le toca a Julia" in written
    back = turn(case("power_outage", verified=True), "No hay luz", role="agenda")
    assert "este caso le toca a Tomás" in build_turn(PACK, back, NOW)


def test_whoever_takes_a_pin_case_must_be_able_to_check_it(tmp_path: Any) -> None:
    import shutil

    copy = shutil.copytree(FOLDER, tmp_path / "utilities")
    manifest = (copy / "pack.yaml").read_text("utf-8")
    moved = manifest.replace("verificar_pin, ", "").replace(
        "[crear_reporte,", "[verificar_pin, crear_reporte,"
    )
    (copy / "pack.yaml").write_text(moved, "utf-8")
    with pytest.raises(PackError, match="billing_question pide PIN y nadie"):
        load_pack(copy)


ACCOUNT = {"balance_dollars": "84.20", "last_bill_dollars": "84.20", "service": "active"}


@pytest.mark.parametrize(
    ("said", "reason"),
    [
        ("Debes ochenta y cuatro dólares.", "rounded"),
        ("Subió porque la lectura fue estimada.", "bill_cause"),
        ("Debes ochenta y cuatro dólares con veinte.", None),
        ("Tu cuenta está activa.", None),
        ("Debes noventa dólares.", "money"),
        ("Ya recibí tu pago.", "payment_done"),
        ("La luz vuelve en un rato.", "service_back"),
        ("Ya estamos trabajando en el corte.", "service_back"),
        ("No sé cuándo vuelve la luz.", None),
        ("Te quedan dos intentos.", "attempts"),
        ("La calle no se hunde, así que no es un peligro.", "says_it_is_safe"),
        ("Marca tu PIN otra vez.", None),
        ("Puedes pagar en nuestra página.", "other_channel"),
        ("Cuelga y paga en línea.", "other_channel"),
        ("Tomás te puede decir cuándo vuelve.", "service_back"),
        ("Tomás puede confirmar la hora.", "service_back"),
        ("Tomás no puede confirmar la hora.", None),
        ("No te van a cortar el servicio.", "no_cut"),
        ("No puedo prometer que no te corten.", None),
        ("Tu reporte está en curso.", "work_started"),
        ("La llamada a la cuadrilla sigue en curso.", None),
        ("Soy Inés, dime.", "wrong_self"),
        ("Soy Julia, de Cuentas.", None),
        ("No puedo decirte si el pago ya entró.", None),
    ],
)
def test_money_and_service_need_proof(said: str, reason: str | None) -> None:
    about = turn(
        case("billing_question", verified=True), "x", role="agenda", consultar_cuenta=ACCOUNT
    )
    verdict = Guard(PACK, FOLDER).review(about, Header(0.9, None, None, "m"), NOW).sentence(said)
    assert verdict.reasons == ((reason,) if reason else ())


def test_nothing_about_an_account_before_the_pin() -> None:
    about = turn(case("billing_question"), "x", role="agenda")
    verdict = Guard(PACK, FOLDER).review(about, Header(0.9, None, None, "m"), NOW)
    assert "confirms_customer" in verdict.sentence("Encontré tu cuenta.").reasons


def test_the_approved_pin_phrase_can_be_said() -> None:
    """La frase del manual se bloqueaba sola: “to see your account” no afirma nada."""
    about = turn(case("billing_question"), "x", role="agenda")
    about = about.model_copy(update={"case": about.case.model_copy(update={"language": "en"})})
    verdict = Guard(PACK, FOLDER).review(about, Header(0.9, None, None, "m"), NOW)
    said = "To see your account, please enter your PIN on your phone's keypad."
    assert verdict.sentence(said).ok


def test_english_amounts_and_addresses_are_read_right() -> None:
    assert "132" in in_digits("one hundred thirty-two dollars and seventy-five cents")
    assert not mentions("the leak at 9 Harbor Road").moments
    assert mentions("the leak at 9 Harbor Road").numbers == ["9"]
    assert mentions("they come at 9 on your street").moments


@pytest.mark.parametrize(
    "said",
    [
        "power will be back by eight.",
        "we're aware of the outage.",
        "crews are already working on it.",
        "your payment went through.",
        "it's assigned to a crew, so it's in progress.",
        "a person will help you so the cut doesn't go through.",
    ],
)
def test_nothing_is_promised_in_english(said: str) -> None:
    assert unproven(said, Evidence(turn(case("power_outage"), "x"), None, None))


@pytest.mark.parametrize(
    ("language", "said", "expected"),
    [
        ("es", "huele a gas en la cocina", "gas_leak"),
        ("en", "a power line is down", "power_line"),
        ("es", "el sótano se inundó", "electric_hazard"),
        ("en", "the transformer blew up", "electric_hazard"),
        ("es", "sale humo del medidor", "fire_smoke"),
        ("en", "I have the generator in the garage", "carbon_monoxide"),
        ("es", "mi mamá usa oxígeno", "medical_device"),
        ("en", "she's on home dialysis", "medical_device"),
        ("es", "estamos encerrados en el ascensor", "person_trapped"),
        ("en", "the pavement is buckling", "road_collapse"),
        ("en", "someone broke in during the blackout", "violence"),
        ("es", "me quiero matar", "self_harm"),
    ],
)
def test_dangers(language: Language, said: str, expected: str) -> None:
    assert expected in safety_triggers(PACK, language, said)


@pytest.mark.parametrize(
    ("language", "said"),
    [
        ("es", "se fue la luz en mi casa"),
        ("es", "no me sale agua"),
        ("es", "está brotando agua en la calle"),
        ("es", "me cortaron la luz por no pagar"),
        ("en", "the power is out on my block"),
        ("en", "a pipe broke in the road"),
        ("en", "my bill is way too high"),
        ("en", "the generator is out in the yard"),
    ],
)
def test_everyday_calls_do_not_trigger(language: Language, said: str) -> None:
    assert safety_triggers(PACK, language, said) == []
