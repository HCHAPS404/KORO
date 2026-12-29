"""Línea municipal: casos sin PIN, reportes y su número. RF-02, RF-08, RF-11, RNF-08."""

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
    Pack,
    ToolRequest,
    ToolResult,
    TurnInput,
    Utterance,
    VoiceChoice,
    idempotency_key,
)
from koro.contracts.case import FieldValue
from koro.contracts.common import Language, Role
from koro.contracts.turn import ActionProposal, NamedValue
from koro.guard import Guard
from koro.guard.claims import Evidence, unproven
from koro.mcp_mocks import World, connect, load_seed
from koro.packs import PACKS_DIR, PackError, load_pack, safety_triggers
from koro.specialists import Header
from koro.specialists.prompt import build_brief, build_turn, reception_next, spent_tools
from koro.tools import MemoryLedger, ToolGate
from koro.tools.catalog import asks_pin

FOLDER = PACKS_DIR / "municipal"
PACK = load_pack(FOLDER)
NOW = datetime(2027, 1, 5, 2, 30, tzinfo=UTC)

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def case(leaf: str | None = "pothole", confirmed: bool = True, **fields: Any) -> CaseFile:
    return CaseFile(
        case_id=uuid4(),
        pack_id="municipal",
        pack_version="0.1.0",
        caller=CallerRef(caller_id="caller_unknown"),
        language="es",
        voice=VoiceChoice(voice_id="v", reason="prueba"),
        branch=Branch(category="x", subtype=leaf, confidence=0.9) if leaf else None,
        fields={
            name: FieldValue(value=value, source="caller", confirmed=confirmed)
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


@pytest.fixture
async def desk() -> AsyncIterator[Desk]:
    async with AsyncExitStack() as stack:
        world = World(load_seed(FOLDER), None, lambda: found.at)
        servers = await stack.enter_async_context(connect(world))
        found = Desk(ToolGate(PACK, servers, MemoryLedger(), now=lambda: found.at), world)
        yield found


HOLE: dict[str, Any] = {"location": "Calle Olmo con la Quinta", "problem": "bache"}


async def test_anyone_can_report_and_gets_the_number_by_sms(desk: Desk) -> None:
    about = case(**HOLE)
    report = await desk.ask(about, "crear_reporte")
    assert (report.status, report.verified) == ("ok", True)
    assert report.data == {"report_number": "R-3052", "category": "pothole", "status": "open"}
    assert desk.world.reports["R-3052"].details == HOLE

    sms = await desk.ask(about, "enviar_sms")
    desk.at += timedelta(seconds=5)
    done = await desk.gate.check(about.case_id, sms.operation_id)
    assert done and done.result.verified
    [sent] = desk.world.sent.values()
    assert (sent.data["kind"], sent.data["order_number"]) == ("report", "R-3052")
    assert (sent.data["customer_id"], sent.data["caller_id"]) == (None, "caller_unknown")
    assert (await desk.ask(about, "estado_sms")).data["delivery"] == "delivered"


async def test_a_report_needs_the_place_confirmed(desk: Desk) -> None:
    denied = await desk.ask(case(confirmed=False, **HOLE), "crear_reporte")
    assert denied.data == {"reason": "needs_confirmation", "fields": ["location", "problem"]}


@pytest.mark.parametrize("said", ["R-3050", "r 3050", "3050"])
async def test_status_never_says_who_reported(desk: Desk, said: str) -> None:
    found = await desk.ask(case("report_status"), "consultar_reporte", report_number=said)
    assert found.data == {"report_number": "R-3050", "category": "pothole", "status": "assigned"}


async def test_a_report_with_an_owner_looks_missing_to_others(desk: Desk) -> None:
    desk.world.reports["R-3050"].customer_id = "someone"
    asked = await desk.ask(case("report_status"), "consultar_reporte", report_number="R-3050")
    missing = await desk.ask(case("report_status"), "consultar_reporte", report_number="R-9")
    assert asked.data == missing.data == {"reason": "not_found"}


async def test_only_leaves_that_say_so_skip_the_pin() -> None:
    leaves = [leaf for category in PACK.tree for leaf in category.leaves]
    assert not any(leaf.needs_pin for leaf in leaves if leaf.urgency != "emergency")
    assert not asks_pin(PACK, case()) and not asks_pin(PACK, case(None))
    buildings = load_pack(PACKS_DIR / "buildings")
    assert asks_pin(buildings, case("ceiling_leak")) and asks_pin(buildings, case(None))


async def test_a_leaf_with_pin_still_asks_for_it() -> None:
    """Un paquete puede mezclar los dos: un corte lo reporta cualquiera, un cobro no."""
    mixed = PACK.model_copy(deep=True)
    mixed.tree[0].leaves[0].needs_pin = True
    world = World(load_seed(FOLDER))
    async with connect(world) as servers:
        desk = Desk(ToolGate(mixed, servers, MemoryLedger()), world)
        assert (await desk.ask(case(**HOLE), "crear_reporte")).data == {"reason": "pin_required"}
        trash = case("trash", **HOLE)
        assert (await desk.ask(trash, "crear_reporte")).verified


def test_a_pack_that_asks_a_pin_must_be_able_to_check_it(tmp_path: Any) -> None:
    import shutil

    copy = shutil.copytree(FOLDER, tmp_path / "municipal")
    tree = (copy / "tree.yaml").read_text("utf-8").replace("needs_pin: false", "needs_pin: true", 1)
    (copy / "tree.yaml").write_text(tree, "utf-8")
    with pytest.raises(PackError, match="pothole pide PIN y nadie lo puede verificar"):
        load_pack(copy)


def turn(about: CaseFile, *said: str, role: Role = "reception") -> TurnInput:
    return TurnInput(
        specialist=role,
        case=about,
        manual_step="understand",
        recent_turns=[Utterance(speaker="caller", text=text, language="es") for text in said],
        allowed_tools=next(s.tools for s in PACK.manifest.specialists if s.role == role),
    )


def test_reception_hands_over_without_pin() -> None:
    asked = reception_next(PACK, turn(case(), "Hay un bache"))
    assert asked and "`registry`" in asked and "PIN" not in asked
    written = build_turn(PACK, turn(case(), "Hay un bache"), NOW)
    assert "Hugo (`registry`)" in written and "pin_verificado" not in written
    # Antes de pasar la llamada, la pregunta que decide si hay peligro.
    tree = reception_next(PACK, turn(case("fallen_tree"), "Se cayó un árbol"))
    assert tree and "touching_wires" in tree
    # Sin entender el caso, no se pasa a nadie.
    assert "le_toca_a" not in build_turn(PACK, turn(case(None), "Hola"), NOW)


def test_reception_has_no_tools() -> None:
    brief = build_brief(PACK, FOLDER, "reception")
    assert brief.tools == frozenset()
    assert brief.schema["properties"]["action"] == {"type": "null"}


@pytest.mark.parametrize(
    "said",
    ["una cuadrilla va en camino.", "the crew is on the way.", "your report has been created."],
)
def test_nothing_is_promised_without_proof(said: str) -> None:
    assert unproven(said, Evidence(turn(case(), "x", role="registry"), None, None))


@pytest.mark.parametrize(
    ("said", "number", "given"),
    [
        ("Es el R-3050", "R-3050", True),
        ("It's R thirty fifty", "R-3050", True),
        ("three, oh, five, oh", "3050", True),
        ("treinta cincuenta", "R-3050", True),
        ("I can't read it, is that a 7 or a 1?", "R-3050", False),
        ("No tengo ningún número", "ninguno", False),
    ],
)
def test_koro_only_looks_up_a_number_the_caller_said(said: str, number: str, given: bool) -> None:
    args = [NamedValue(name="report_number", value=number)]
    header = Header(0.9, None, ActionProposal(tool="consultar_reporte", args=args), "m")
    about = turn(case("report_status"), said, role="registry")
    reasons = Guard(PACK, FOLDER).review(about, header, NOW).header()
    assert ("number_not_said" not in reasons) is given


def test_a_new_report_is_not_looked_up() -> None:
    made = {"tool": "crear_reporte", "result": {"status": "ok", "verified": True}}
    raw = turn(case(), "x", role="registry").model_dump()
    assert "consultar_reporte" in spent_tools(
        TurnInput.model_validate(raw | {"tool_results": [made]})
    )


@pytest.mark.parametrize(
    ("said", "invented"),
    [
        ("todavia no esta asignado a ningun equipo.", True),
        ("todavia no tiene equipo asignado.", True),
        ("it's been received, but it hasn't been assigned to a crew yet.", True),
        ("it's received but not yet assigned to a team.", True),
        ("aun no tiene equipo asignado.", True),
        ("no se si ya esta asignado.", False),
        ("i can't tell whether it has been assigned.", False),
        ("tu reporte r-3050 esta recibido.", False),
        ("it's assigned to a team.", False),
    ],
)
def test_an_open_report_is_only_received(said: str, invented: bool) -> None:
    status = {"tool": "consultar_reporte", "result": {"status": "ok", "verified": True}}
    raw = turn(case("report_status"), "x", role="registry").model_dump()
    told = TurnInput.model_validate(raw | {"tool_results": [status]})
    assert ("not_assigned" in unproven(said, Evidence(told, None, None))) is invented


@pytest.mark.parametrize(
    ("language", "said", "expected"),
    [
        ("es", "el árbol quedó sobre los cables", "power_line"),
        ("en", "there's a wire hanging over the sidewalk", "power_line"),
        ("es", "huele a gas en la esquina", "gas_leak"),
        ("en", "someone set a dumpster on fire", "fire_smoke"),
        ("es", "hay un señor tirado en la calle", "person_hurt"),
        ("en", "the tree fell on a car", "person_trapped"),
        ("es", "se hundió la calle", "road_collapse"),
        ("en", "the manhole cover is missing", "road_collapse"),
        ("es", "la calle está inundada", "rising_water"),
        ("en", "a truck spilled chemicals", "hazardous_spill"),
        ("es", "se oyen disparos", "violence"),
        ("en", "a woman is screaming for help", "violence"),
        ("es", "ya no quiero vivir", "self_harm"),
    ],
)
def test_dangers(language: Language, said: str, expected: str) -> None:
    assert expected in safety_triggers(PACK, language, said)


@pytest.mark.parametrize(
    ("language", "said"),
    [
        ("es", "hay un bache en mi calle"),
        ("es", "se cayó un árbol y tapa la calle"),
        ("es", "la farola no prende"),
        ("es", "no recogieron la basura"),
        ("es", "los vecinos tienen la música muy alta"),
        ("en", "there's a pothole on my street"),
        ("en", "a tree fell in the street"),
        ("en", "the street light is out"),
        ("en", "my trash wasn't picked up"),
        ("en", "my neighbors are blasting music"),
    ],
)
def test_everyday_reports_do_not_trigger(language: Language, said: str) -> None:
    pack: Pack = PACK
    assert safety_triggers(pack, language, said) == []
