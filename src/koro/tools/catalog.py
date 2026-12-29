"""Las herramientas que existen: qué propone el modelo y qué completa el servidor."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal, Self

from pydantic import Field, field_validator, model_validator

from koro.contracts import CaseFile, Pack
from koro.contracts.common import Contract

from .ledger import Entry

type Server = Literal["operations", "telephony"]


def asks_pin(pack: Pack, case: CaseFile) -> bool:
    """Si el caso exige saber quién llama. Sin situación todavía, basta con que alguna lo exija."""
    leaves = [leaf for category in pack.tree for leaf in category.leaves]
    leaf_id = case.branch.subtype if case.branch else None
    leaf = next((item for item in leaves if item.id == leaf_id), None)
    if leaf:
        return leaf.needs_pin
    return any(item.needs_pin for item in leaves if item.urgency != "emergency")


def checks_pin(pack: Pack, role: str) -> bool:
    """Si ese especialista puede verificar a quien llama."""
    return any(
        item.role == role and "verificar_pin" in item.tools for item in pack.manifest.specialists
    )


def fits(pack: Pack, case: CaseFile, tool: str) -> bool:
    """Falso si la situación no lleva cuadrilla ni técnico: a nadie se le manda uno de más."""
    if tool != "llamar_tecnico" or case.branch is None:
        return True
    leaves = {leaf.id: leaf for category in pack.tree for leaf in category.leaves}
    leaf = leaves.get(case.branch.subtype or "")
    return leaf is None or tool in leaf.required_actions


class Denied(Exception):
    """La puerta no deja pasar la petición."""

    def __init__(self, reason: str, **data: Any) -> None:
        super().__init__(reason)
        self.data = {"reason": reason, **data}


@dataclass(frozen=True)
class Context:
    case: CaseFile
    pack: Pack
    entries: list[Entry]

    def last_ok(self, *tools: str) -> Entry | None:
        """El último resultado comprobado. De aquí salen los datos, no de lo que diga el modelo."""
        found = [e for e in self.entries if e.tool in tools and e.result.verified]
        return max(found, key=lambda entry: entry.updated_at, default=None)

    @property
    def customer_id(self) -> Any:
        identity = self.last_ok("verificar_pin")
        if not self.case.verified or identity is None:
            raise Denied("pin_required")
        return identity.result.data["customer_id"]

    @property
    def account(self) -> Any:
        """La cuenta de quien llama, o None si el caso no pide PIN y no lo marcó."""
        if self.case.verified or asks_pin(self.pack, self.case):
            return self.customer_id
        return None

    @property
    def leaf_id(self) -> str:
        branch = self.case.branch
        return (branch.subtype or branch.category) if branch else "generic"

    def confirmed_fields(
        self, *, also: tuple[str, ...] = (), without: tuple[str, ...] = ()
    ) -> dict[str, Any]:
        """Datos que quien llama ya confirmó, o Denied con los que faltan (RF-11)."""
        leaves = {leaf.id: leaf for category in self.pack.tree for leaf in category.leaves}
        leaf = leaves.get(self.leaf_id)
        wanted = leaf.template if leaf else "generic"
        template = next((item for item in self.pack.templates if item.id == wanted), None)
        required = {f.name for f in template.fields if f.required} if template else set[str]()
        # Quién es lo da la verificación, no la conversación.
        identity = self.pack.manifest.identity_field
        required = (required | set(also)) - set(without) - {identity}
        fields = {k: v.value for k, v in self.case.fields.items() if v.confirmed and k != identity}
        missing = sorted(required - fields.keys())
        if missing:
            raise Denied("needs_confirmation", fields=missing)
        return {name: value for name, value in fields.items() if name not in without}


class NoArgs(Contract):
    pass


class PinArgs(Contract):
    pin: str = Field(pattern=r"^\d{4,8}$")


class SlotArgs(Contract):
    part_of_day: Literal["morning", "afternoon"] | None = None


class StatusArgs(Contract):
    order_number: str | None = None


class ReportArgs(Contract):
    report_number: str = Field(min_length=1)


class AssignmentArgs(Contract):
    accepted: bool
    eta_time: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")

    @field_validator("eta_time", mode="before")
    @classmethod
    def _to_24_hours(cls, value: Any) -> Any:
        """El modelo repite la hora como se dijo: al convertirla él, a veces la corre una hora."""
        try:
            return datetime.strptime(value.strip().upper(), "%I:%M %p").strftime("%H:%M")
        except (AttributeError, ValueError):
            return value

    @model_validator(mode="after")
    def _accepted_has_time(self) -> Self:
        if self.accepted and self.eta_time is None:
            raise ValueError("si acepta, falta la hora")
        return self


def _caller(ctx: Context) -> dict[str, Any]:
    return {"caller_id": ctx.case.caller.caller_id}


def _identity(ctx: Context) -> dict[str, Any]:
    said = ctx.case.fields.get(ctx.pack.manifest.identity_field)
    return {
        "case_id": str(ctx.case.case_id),
        "caller_id": ctx.case.caller.caller_id,
        "identity": str(said.value) if said else None,
    }


def _order(ctx: Context) -> dict[str, Any]:
    return {
        "customer_id": ctx.customer_id,
        "category": ctx.leaf_id,
        "urgency": ctx.case.effective_urgency or "urgent",
        "details": ctx.confirmed_fields(without=("visit_slot",)),
    }


def _report(ctx: Context) -> dict[str, Any]:
    return {
        "customer_id": ctx.account,
        "caller_id": ctx.case.caller.caller_id,
        "category": ctx.leaf_id,
        "urgency": ctx.case.effective_urgency or "routine",
        "details": ctx.confirmed_fields(),
    }


def _report_status(ctx: Context) -> dict[str, Any]:
    return {"customer_id": ctx.account}


def _visit(ctx: Context) -> dict[str, Any]:
    customer_id = ctx.customer_id
    details = ctx.confirmed_fields(also=("visit_slot",))
    return {
        "customer_id": customer_id,
        "category": ctx.leaf_id,
        "slot_id": str(details.pop("visit_slot")),
        "details": details,
    }


def _customer(ctx: Context) -> dict[str, Any]:
    return {"customer_id": ctx.customer_id}


def _pin_only(ctx: Context) -> dict[str, Any]:
    assert ctx.customer_id
    return {}


def _location(ctx: Context) -> dict[str, Any]:
    return {"customer_id": ctx.customer_id, "language": ctx.case.language}


def _number(entry: Entry) -> Any:
    data = entry.result.data
    return data.get("order_number") or data["report_number"]


def _open_order(ctx: Context) -> Entry:
    order = ctx.last_ok("crear_orden", "crear_reporte")
    if order is None:
        raise Denied("no_order")
    return order


def _call(ctx: Context) -> dict[str, Any]:
    if not fits(ctx.pack, ctx.case, "llamar_tecnico"):
        raise Denied("not_for_this_case")
    # Una fuga en la calle la reporta cualquiera, y la cuadrilla sale igual.
    assert ctx.customer_id if asks_pin(ctx.pack, ctx.case) else True
    return {
        "order_number": _number(_open_order(ctx)),
        "category": ctx.leaf_id,
        "urgency": ctx.case.effective_urgency or "urgent",
    }


def _sms(ctx: Context) -> dict[str, Any]:
    done = ctx.last_ok("crear_orden", "reservar_visita", "crear_reporte")
    # Solo un reporte abierto a cualquiera sale sin cuenta: va al número que llama.
    customer_id = ctx.account if done and done.tool == "crear_reporte" else ctx.customer_id
    if done is None:
        raise Denied("nothing_to_notify")
    call = ctx.last_ok("llamar_tecnico") if done.tool != "reservar_visita" else None
    return {
        "customer_id": customer_id,
        "caller_id": ctx.case.caller.caller_id,
        "language": ctx.case.language,
        "kind": {"crear_orden": "order", "crear_reporte": "report"}.get(done.tool, "visit"),
        "order_number": _number(done),
        "start": done.result.data.get("start"),
        "arrival": call.result.data.get("arrival") if call else None,
    }


def _sms_status(ctx: Context) -> dict[str, Any]:
    if not ctx.last_ok("crear_reporte"):
        assert ctx.customer_id
    sent = [entry for entry in ctx.entries if entry.tool == "enviar_sms"]
    if not sent:
        raise Denied("no_sms")
    return {"message_key": max(sent, key=lambda entry: entry.updated_at).key}


def _handoff(ctx: Context) -> dict[str, Any]:
    flag = ctx.case.safety_flag
    return {
        "reason": flag.trigger_id if flag else "requested",
        "urgency": ctx.case.effective_urgency or "urgent",
    }


def _assignment(ctx: Context) -> dict[str, Any]:
    if not any(entry.tool == "llamar_tecnico" for entry in ctx.entries):
        raise Denied("no_call")
    return {"order_number": _number(_open_order(ctx))}


@dataclass(frozen=True)
class ToolSpec:
    server: Server
    about: str
    """Lo que lee el modelo para saber cuándo proponerla y con qué argumentos."""
    args: type[Contract]
    """Lo único que puede proponer el modelo (o el teclado, para el PIN)."""
    fill: Callable[[Context], dict[str, Any]]
    """Lo que completa el servidor. Exige el PIN al pedir `customer_id`."""
    writes: bool = False
    """Tiene efecto: lleva llave de idempotencia y se comprueba después."""
    retry: bool = True
    secret: bool = False
    """El modelo nunca la ve: la pide el servidor con lo que se marcó en el teclado."""
    wait: timedelta = timedelta(minutes=1)
    """Cuánto esperar el desenlace si queda `pending`."""


CATALOG: dict[str, ToolSpec] = {
    "buscar_cliente": ToolSpec(
        "operations",
        "Dice si el número desde el que llaman está registrado. Sin argumentos.",
        NoArgs,
        _caller,
    ),
    # Sin reintento: si se pierde la respuesta, repetirla gastaría un intento de quien llama.
    "verificar_pin": ToolSpec(
        "operations",
        "Comprueba el PIN marcado en el teclado.",
        PinArgs,
        _identity,
        retry=False,
        secret=True,
    ),
    "crear_orden": ToolSpec(
        "operations",
        "Crea la orden con los datos confirmados del expediente. Sin argumentos.",
        NoArgs,
        _order,
        writes=True,
    ),
    "crear_reporte": ToolSpec(
        "operations",
        "Registra el reporte con los datos confirmados del expediente. Sin argumentos.",
        NoArgs,
        _report,
        writes=True,
    ),
    "consultar_reporte": ToolSpec(
        "operations",
        "Dice cómo va un reporte. `report_number`: el número que dio la persona.",
        ReportArgs,
        _report_status,
    ),
    "ver_horarios": ToolSpec(
        "operations",
        "Horarios libres para una visita. `part_of_day` es opcional: morning o afternoon.",
        SlotArgs,
        _pin_only,
    ),
    "reservar_visita": ToolSpec(
        "operations",
        "Reserva el horario confirmado en el dato `visit_slot`. Sin argumentos.",
        NoArgs,
        _visit,
        writes=True,
    ),
    "consultar_estado": ToolSpec(
        "operations",
        "Órdenes y visitas de quien llama. `order_number` es opcional.",
        StatusArgs,
        _customer,
    ),
    "consultar_cuenta": ToolSpec(
        "operations",
        "Saldo, última factura y si el servicio está activo, de quien llama. Sin argumentos.",
        NoArgs,
        _customer,
    ),
    "confirmar_asignacion": ToolSpec(
        "operations",
        "Registra la respuesta del técnico: `accepted` y, si acepta, `eta_time` como 9:30 PM.",
        AssignmentArgs,
        _assignment,
        writes=True,
    ),
    "pedir_ubicacion": ToolSpec(
        "telephony",
        "Manda por SMS un enlace que, al abrirlo, comparte la ubicación. Sin argumentos.",
        NoArgs,
        _location,
        writes=True,
        wait=timedelta(minutes=2),
    ),
    "llamar_tecnico": ToolSpec(
        "telephony",
        "Llama al técnico o la cuadrilla de turno por lo ya registrado. Sin argumentos.",
        NoArgs,
        _call,
        writes=True,
        wait=timedelta(minutes=2),
    ),
    "enviar_sms": ToolSpec(
        "telephony",
        "Envía por SMS el número y la hora ya comprobados. Sin argumentos.",
        NoArgs,
        _sms,
        writes=True,
    ),
    "estado_sms": ToolSpec(
        "telephony", "Dice si el SMS llegó. Sin argumentos.", NoArgs, _sms_status
    ),
    "traspasar_humano": ToolSpec(
        "telephony", "Pasa la llamada a una persona. Sin argumentos.", NoArgs, _handoff, writes=True
    ),
}
