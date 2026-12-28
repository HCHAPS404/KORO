"""El negocio de mentira: clientes, órdenes, visitas, técnico, ubicación, SMS y traspasos.

Toda respuesta trae `state`: done, pending o failed (con `reason`).
"""

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo

from pydantic import Field

from koro.contracts.common import Contract, NonEmpty, Slug
from koro.packs import read_yaml

PIN_ATTEMPTS = 2
SLOTS_SHOWN = 6

type Fault = Literal["error", "timeout", "lost"]
"""error: falla. timeout: no hace nada ni contesta. lost: lo hace, pero la respuesta se pierde."""


class Script(Contract):
    """Lo que va a pasar en una prueba. Se puede cambiar en mitad de la llamada."""

    technician: Literal["accepts", "rejects", "no_answer", "manual"] = "accepts"
    """manual: nadie contesta solo; la respuesta llega con `confirmar_asignacion`."""
    technician_seconds: float = 5
    eta_minutes: int = 40
    sms: Literal["delivered", "undelivered"] = "delivered"
    sms_seconds: float = 1
    location: Literal["shared", "ignored"] = "shared"
    """ignored: nadie abre el enlace."""
    location_seconds: float = 8
    place: str = "I-95 North, shoulder near exit 12"
    human: Literal["connected", "no_answer"] = "connected"
    human_seconds: float = 2
    faults: dict[Slug, list[Fault]] = Field(default_factory=dict)
    """Por herramienta, un fallo por llamada, en orden."""


class Account(Contract):
    """Lo que ve quien llama de su propia cuenta. El servidor hace las restas, no el modelo."""

    service: Literal["active", "suspended"]
    balance_dollars: str = Field(pattern=r"^\d+\.\d\d$")
    due_in_days: int
    """Negativo si ya venció."""
    last_bill_dollars: str = Field(pattern=r"^\d+\.\d\d$")
    previous_bill_dollars: str = Field(pattern=r"^\d+\.\d\d$")
    last_reading: Literal["actual", "estimated"]


class SeedCustomer(Contract):
    customer_id: Slug
    caller_ids: list[Slug]
    identity: NonEmpty
    """Lo que dice quien llama desde otro teléfono: unidad, número de socio."""
    pin: str = Field(pattern=r"^\d{4,8}$")
    account: Account | None = None


class SeedOrder(Contract):
    number: NonEmpty
    customer_id: Slug | None = None
    """None: un reporte que cualquiera puede consultar con su número."""
    category: Slug
    status: Literal["open", "scheduled", "assigned", "closed"]
    visit_in_days: int | None = None
    window: str | None = None
    arrival_in_minutes: int | None = None


class Seed(Contract):
    identity_field: Slug = "unit"
    timezone: NonEmpty
    visit_windows: list[str] = Field(default_factory=list)
    order_prefix: NonEmpty
    customers: list[SeedCustomer] = Field(default_factory=list)
    orders: list[SeedOrder] = Field(default_factory=list)
    reports: list[SeedOrder] = Field(default_factory=list)


def load_seed(folder: Path) -> Seed:
    """En seed.yaml, la identidad lleva el nombre que le da el paquete."""
    manifest = read_yaml(folder / "pack.yaml")
    name = manifest.get("identity_field", "unit")
    seed = read_yaml(folder / "seed.yaml")
    for customer in seed.get("customers", []):
        customer["identity"] = customer.pop(name, None)
    return Seed.model_validate({"timezone": manifest["timezone"], "identity_field": name} | seed)


@dataclass
class Order:
    number: str
    customer_id: str | None
    category: str
    status: str
    details: dict[str, Any] = field(default_factory=dict)
    urgency: str | None = None
    start: datetime | None = None
    end: datetime | None = None
    accepted: bool | None = None
    arrival: datetime | None = None

    def view(self) -> dict[str, Any]:
        shown = {
            "order_number": self.number,
            "category": self.category,
            "status": self.status,
            "start": self.start and self.start.isoformat(),
            "end": self.end and self.end.isoformat(),
            "arrival": self.arrival and self.arrival.isoformat(),
        }
        return {name: value for name, value in shown.items() if value is not None}


@dataclass
class Sent:
    """Algo que salió por teléfono y se resuelve después."""

    kind: Literal["call", "sms", "handoff", "location"]
    ends_at: datetime
    data: dict[str, Any]


def done(**data: Any) -> dict[str, Any]:
    return {"state": "done", **data}


def failed(reason: str, **data: Any) -> dict[str, Any]:
    return {"state": "failed", "reason": reason, **data}


class World:
    def __init__(
        self,
        seed: Seed,
        script: Script | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.seed = seed
        self.script = script or Script()
        self.zone = ZoneInfo(seed.timezone)
        self._now = now
        self.orders = {item.number: self._seeded(item) for item in seed.orders}
        self.reports = {item.number: self._seeded(item) for item in seed.reports}
        self.taken = {order.start for order in self.orders.values() if order.start}
        self.sent: dict[str, Sent] = {}
        self._results: dict[str, Callable[[], dict[str, Any]]] = {}
        self._wrong_pins: dict[str, int] = {}
        numbers = [int(number.rsplit("-", 1)[1]) for number in (*self.orders, *self.reports)]
        self._next = max(numbers, default=1000) + 1

    def now(self) -> datetime:
        return self._now().astimezone(self.zone)

    # Operaciones

    def find_customer(self, caller_id: str) -> dict[str, Any]:
        """Solo dice si el número es conocido: antes del PIN no se revela nada más."""
        return done(known=any(caller_id in item.caller_ids for item in self.seed.customers))

    def check_pin(
        self, case_id: str, caller_id: str, identity: str | None, pin: str
    ) -> dict[str, Any]:
        """Un número desconocido se verifica con su identidad y PIN. Todo fallo suena igual."""
        wrong = self._wrong_pins.get(case_id, 0)
        if wrong >= PIN_ATTEMPTS:
            return failed("pin_locked", attempts_left=0)
        said = _code(identity or "")
        by_identity = [c for c in self.seed.customers if said and _code(c.identity) == said]
        by_caller = [c for c in self.seed.customers if caller_id in c.caller_ids]
        customer = next(iter(by_identity if identity else by_caller), None)
        if customer is None or customer.pin != pin:
            self._wrong_pins[case_id] = wrong + 1
            return failed("pin_incorrect", attempts_left=PIN_ATTEMPTS - wrong - 1)
        return done(
            customer_id=customer.customer_id, **{self.seed.identity_field: customer.identity}
        )

    def create_order(
        self, key: str, customer_id: str, category: str, urgency: str, details: dict[str, Any]
    ) -> dict[str, Any]:
        if key not in self._results:
            order = Order(self._number(), customer_id, category, "open", details, urgency)
            self._save(key, order)
        return self._results[key]()

    def create_report(
        self,
        key: str,
        customer_id: str | None,
        category: str,
        urgency: str,
        details: dict[str, Any],
    ) -> dict[str, Any]:
        if key not in self._results:
            report = Order(self._number(), customer_id, category, "open", details, urgency)
            self.reports[report.number] = report
            self._results[key] = lambda: done(**_report_view(report))
        return self._results[key]()

    def report_status(self, customer_id: str | None, report_number: str) -> dict[str, Any]:
        """Nunca dice quién lo hizo ni sus detalles. Uno ajeno responde como si no existiera."""
        said = _code(report_number)
        for number, report in self.reports.items():
            # Quien llama a veces da solo las cifras.
            same = said in (_code(number), re.sub(r"\D", "", number))
            if same and report.customer_id in (None, customer_id):
                return done(**_report_view(report))
        return failed("not_found")

    def slots(self, part_of_day: str | None) -> dict[str, Any]:
        """Próximos días hábiles, sin los horarios ocupados."""
        found = []
        for days in range(1, 15):
            for window in self.seed.visit_windows:
                start, end = self._window(days, window)
                part = "morning" if start.hour < 12 else "afternoon"
                if start.weekday() > 4 or start in self.taken or part_of_day not in (None, part):
                    continue
                found.append(
                    {
                        "slot_id": slot_id(start),
                        "start": start.isoformat(),
                        "end": end.isoformat(),
                    }
                )
        return done(slots=found[:SLOTS_SHOWN])

    def book(
        self, key: str, customer_id: str, slot: str, category: str, details: dict[str, Any]
    ) -> dict[str, Any]:
        if key in self._results:
            return self._results[key]()
        for days in range(1, 15):
            for window in self.seed.visit_windows:
                start, end = self._window(days, window)
                if slot_id(start) != slot or start.weekday() > 4:
                    continue
                if start in self.taken:
                    return failed("slot_taken")
                self.taken.add(start)
                order = Order(self._number(), customer_id, category, "scheduled", details)
                order.start, order.end = start, end
                self._save(key, order)
                return self._results[key]()
        return failed("unknown_slot")

    def status(self, customer_id: str, order_number: str | None) -> dict[str, Any]:
        """Una orden ajena y una que no existe responden lo mismo."""
        wanted = order_number and order_number.strip().upper()
        mine = [
            order.view()
            for order in self.orders.values()
            if order.customer_id == customer_id and wanted in (None, "", order.number)
        ]
        return done(orders=mine) if mine else failed("not_found")

    def account(self, customer_id: str) -> dict[str, Any]:
        found = next((c.account for c in self.seed.customers if c.customer_id == customer_id), None)
        if found is None:
            return failed("not_found")
        due = self.now().date() + timedelta(days=found.due_in_days)
        change = Decimal(found.last_bill_dollars) - Decimal(found.previous_bill_dollars)
        return done(
            service=found.service,
            balance_dollars=found.balance_dollars,
            due_date=datetime.combine(due, time(23, 59), self.zone).isoformat(),
            overdue=found.due_in_days < 0 and Decimal(found.balance_dollars) > 0,
            last_bill_dollars=found.last_bill_dollars,
            previous_bill_dollars=found.previous_bill_dollars,
            last_bill_is_higher_by_dollars=str(change) if change > 0 else "0.00",
            last_reading=found.last_reading,
        )

    def assign(
        self, key: str, order_number: str, accepted: bool, eta_time: str | None
    ) -> dict[str, Any]:
        order = self._registered(order_number)
        if order is None:
            return failed("not_found")
        if key not in self._results:
            arrival = None
            if accepted and eta_time:
                now = self.now()
                arrival = datetime.combine(now.date(), time.fromisoformat(eta_time), self.zone)
                if arrival < now:
                    arrival += timedelta(days=1)
            self._answer(order, accepted, arrival)
            self._results[key] = lambda: done(accepted=accepted, **order.view())
        return self._results[key]()

    def assignment(self, order_number: str) -> dict[str, Any]:
        order = self._registered(order_number)
        if order is None:
            return failed("not_found")
        self._technician_answers(order)
        if order.accepted is None:
            return {"state": "pending"}
        return done(**order.view()) if order.accepted else failed("rejected")

    def recorded(self, key: str) -> dict[str, Any]:
        return self._results[key]() if key in self._results else failed("not_found")

    # Telefonía

    def send(
        self, key: str, kind: Literal["call", "sms", "handoff", "location"], data: dict[str, Any]
    ) -> dict[str, Any]:
        if key not in self.sent:
            seconds = {
                "call": self.script.technician_seconds,
                "sms": self.script.sms_seconds,
                "handoff": self.script.human_seconds,
                "location": self.script.location_seconds,
            }[kind]
            self.sent[key] = Sent(kind, self.now() + timedelta(seconds=seconds), data)
        return self.delivery(key)

    def delivery(self, key: str) -> dict[str, Any]:
        sent = self.sent.get(key)
        if sent is None:
            return failed("not_found")
        if self.now() < sent.ends_at:
            return {"state": "pending"}
        match sent.kind:
            case "sms":
                bad = self.script.sms == "undelivered"
                return failed("undelivered") if bad else done(delivery="delivered")
            case "handoff":
                bad = self.script.human == "no_answer"
                return failed("no_answer") if bad else done(connected=True)
            case "location":
                shared = self.script.location == "shared"
                return done(location=self.script.place) if shared else {"state": "pending"}
            case "call":
                bad = self.script.technician == "no_answer"
                return failed("no_answer") if bad else {"state": "pending"}

    # Interno

    def _registered(self, number: str) -> Order | None:
        return self.orders.get(number) or self.reports.get(number)

    def _technician_answers(self, order: Order) -> None:
        """El técnico simulado contesta cuando pasa su tiempo."""
        if order.accepted is not None or self.script.technician not in ("accepts", "rejects"):
            return
        calls = [
            sent
            for sent in self.sent.values()
            if sent.kind == "call" and sent.data["order_number"] == order.number
        ]
        if any(self.now() >= call.ends_at for call in calls):
            accepted = self.script.technician == "accepts"
            eta = (self.now() + timedelta(minutes=self.script.eta_minutes)).replace(
                second=0, microsecond=0
            )
            self._answer(order, accepted, eta if accepted else None)

    def _answer(self, order: Order, accepted: bool, arrival: datetime | None) -> None:
        order.accepted, order.arrival = accepted, arrival
        order.status = "assigned" if accepted else "open"

    def _save(self, key: str, order: Order) -> None:
        self.orders[order.number] = order
        self._results[key] = lambda: done(**order.view())

    def _number(self) -> str:
        self._next += 1
        return f"{self.seed.order_prefix}-{self._next - 1}"

    def _window(self, days: int, window: str) -> tuple[datetime, datetime]:
        day = self.now().date() + timedelta(days=days)
        start, end = (time.fromisoformat(part) for part in window.split("-"))
        return datetime.combine(day, start, self.zone), datetime.combine(day, end, self.zone)

    def _seeded(self, item: SeedOrder) -> Order:
        order = Order(item.number, item.customer_id, item.category, item.status)
        if item.visit_in_days is not None and item.window:
            order.start, order.end = self._window(item.visit_in_days, item.window)
        if item.arrival_in_minutes is not None:
            order.accepted = True
            order.arrival = (self.now() + timedelta(minutes=item.arrival_in_minutes)).replace(
                second=0, microsecond=0
            )
        return order


def _report_view(report: Order) -> dict[str, Any]:
    view = {
        "report_number": report.number,
        "category": report.category,
        "status": report.status,
    }
    return view | ({"arrival": report.arrival.isoformat()} if report.arrival else {})


def _code(text: str) -> str:
    """“r-204” y “R 204” son el mismo número."""
    return re.sub(r"\W", "", text).upper()


def slot_id(start: datetime) -> str:
    return start.strftime("s_%Y%m%d_%H%M")
