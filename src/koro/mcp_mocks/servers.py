"""Los dos servidores MCP. Comparten un `World`, así la llamada y la orden cuentan lo mismo."""

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any

from mcp import Client
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from koro.tools.catalog import Server

from .world import World

HANG_SECONDS = 60

# Sin `type`: con un alias nuevo, el SDK envuelve la respuesta en {"result": ...}.
Data = dict[str, Any]
Details = dict[str, str | int | float | bool]


async def _play(world: World, tool: str, act: Callable[[], Data]) -> Data:
    """Hace la acción, o el fallo que pida el guion."""
    queue = world.script.faults.get(tool, [])
    fault = queue.pop(0) if queue else None
    if fault == "error":
        raise ToolError("fallo simulado")
    result = {} if fault == "timeout" else act()
    if fault:
        await asyncio.sleep(HANG_SECONDS)
        raise ToolError("fallo simulado")
    return result


def operations_server(world: World) -> MCPServer:
    server = MCPServer("koro-mock-operations", log_level="WARNING")

    @server.tool()
    async def buscar_cliente(caller_id: str) -> Data:
        """Dice si el número de quien llama está registrado."""
        return await _play(world, "buscar_cliente", lambda: world.find_customer(caller_id))

    @server.tool()
    async def verificar_pin(
        case_id: str, caller_id: str, pin: str, identity: str | None = None
    ) -> Data:
        """Comprueba el PIN. Dos intentos por caso."""
        return await _play(
            world, "verificar_pin", lambda: world.check_pin(case_id, caller_id, identity, pin)
        )

    @server.tool()
    async def crear_orden(
        idempotency_key: str, customer_id: str, category: str, urgency: str, details: Details
    ) -> Data:
        """Crea una orden de trabajo."""
        return await _play(
            world,
            "crear_orden",
            lambda: world.create_order(idempotency_key, customer_id, category, urgency, details),
        )

    @server.tool()
    async def crear_reporte(
        idempotency_key: str,
        caller_id: str,
        category: str,
        urgency: str,
        details: Details,
        customer_id: str | None = None,
    ) -> Data:
        """Registra un reporte. Sin `customer_id`, es de cualquiera que llame."""
        return await _play(
            world,
            "crear_reporte",
            lambda: world.create_report(idempotency_key, customer_id, category, urgency, details),
        )

    @server.tool()
    async def consultar_reporte(report_number: str, customer_id: str | None = None) -> Data:
        """Cómo va un reporte, sin decir quién lo hizo."""
        return await _play(
            world, "consultar_reporte", lambda: world.report_status(customer_id, report_number)
        )

    @server.tool()
    async def ver_horarios(part_of_day: str | None = None) -> Data:
        """Horarios libres para una visita."""
        return await _play(world, "ver_horarios", lambda: world.slots(part_of_day))

    @server.tool()
    async def reservar_visita(
        idempotency_key: str, customer_id: str, slot_id: str, category: str, details: Details
    ) -> Data:
        """Reserva un horario."""
        return await _play(
            world,
            "reservar_visita",
            lambda: world.book(idempotency_key, customer_id, slot_id, category, details),
        )

    @server.tool()
    async def consultar_estado(customer_id: str, order_number: str | None = None) -> Data:
        """Órdenes y visitas de un cliente."""
        return await _play(
            world, "consultar_estado", lambda: world.status(customer_id, order_number)
        )

    @server.tool()
    async def consultar_cuenta(customer_id: str) -> Data:
        """Saldo, última factura y estado del servicio de un cliente."""
        return await _play(world, "consultar_cuenta", lambda: world.account(customer_id))

    @server.tool()
    async def confirmar_asignacion(
        idempotency_key: str, order_number: str, accepted: bool, eta_time: str | None = None
    ) -> Data:
        """Registra la respuesta del técnico, con hora local HH:MM si acepta."""
        return await _play(
            world,
            "confirmar_asignacion",
            lambda: world.assign(idempotency_key, order_number, accepted, eta_time),
        )

    @server.tool()
    async def comprobar(idempotency_key: str) -> Data:
        """Lo que quedó registrado con una llave. Solo lo usa la puerta."""
        return await _play(world, "comprobar", lambda: world.recorded(idempotency_key))

    @server.tool()
    async def comprobar_asignacion(order_number: str) -> Data:
        """Si el técnico ya aceptó o rechazó una orden. Solo lo usa la puerta."""
        return await _play(world, "comprobar_asignacion", lambda: world.assignment(order_number))

    return server


def telephony_server(world: World) -> MCPServer:
    server = MCPServer("koro-mock-telephony", log_level="WARNING")

    @server.tool()
    async def llamar_tecnico(
        idempotency_key: str, order_number: str, category: str, urgency: str
    ) -> Data:
        """Llama al técnico de turno por una orden."""
        data = {"order_number": order_number, "category": category, "urgency": urgency}
        return await _play(
            world, "llamar_tecnico", lambda: world.send(idempotency_key, "call", data)
        )

    @server.tool()
    async def pedir_ubicacion(idempotency_key: str, customer_id: str, language: str) -> Data:
        """Manda un enlace por SMS. Termina cuando quien llama comparte dónde está."""
        data = {"customer_id": customer_id, "language": language}
        return await _play(
            world, "pedir_ubicacion", lambda: world.send(idempotency_key, "location", data)
        )

    @server.tool()
    async def enviar_sms(
        idempotency_key: str,
        caller_id: str,
        language: str,
        kind: str,
        order_number: str,
        customer_id: str | None = None,
        start: str | None = None,
        arrival: str | None = None,
    ) -> Data:
        """Envía la confirmación; sin cuenta, al número que llama. El texto lo escribe telefonía."""
        data = {
            "customer_id": customer_id,
            "caller_id": caller_id,
            "language": language,
            "kind": kind,
            "order_number": order_number,
            "start": start,
            "arrival": arrival,
        }
        return await _play(world, "enviar_sms", lambda: world.send(idempotency_key, "sms", data))

    @server.tool()
    async def estado_sms(message_key: str) -> Data:
        """Estado de entrega de un SMS."""

        def read() -> Data:
            reply = world.delivery(message_key)
            word = {"done": "delivered", "pending": "sent", "failed": "undelivered"}
            return {"state": "done", "delivery": word[reply["state"]]}

        return await _play(world, "estado_sms", read)

    @server.tool()
    async def traspasar_humano(idempotency_key: str, reason: str, urgency: str) -> Data:
        """Pasa la llamada a una persona."""
        data = {"reason": reason, "urgency": urgency}
        return await _play(
            world, "traspasar_humano", lambda: world.send(idempotency_key, "handoff", data)
        )

    @server.tool()
    async def comprobar(idempotency_key: str) -> Data:
        """En qué quedó una llamada, un SMS o un traspaso. Solo lo usa la puerta."""
        return await _play(world, "comprobar", lambda: world.delivery(idempotency_key))

    return server


@asynccontextmanager
async def connect(world: World) -> AsyncIterator[dict[Server, Client]]:
    """Conecta los dos servidores en el mismo proceso, sin red."""
    async with (
        Client(operations_server(world)) as operations,
        Client(telephony_server(world)) as telephony,
    ):
        yield {"operations": operations, "telephony": telephony}
