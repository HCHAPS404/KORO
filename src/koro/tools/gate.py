"""Único camino a un efecto: permisos, plazo, llave, un reintento y comprobación."""

import asyncio
import hashlib
import json
import logging
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from time import perf_counter
from typing import Any, Protocol
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import JsonValue, ValidationError

from koro.contracts import (
    ActionRecord,
    CaseFile,
    Pack,
    ToolCompletion,
    ToolOutcome,
    ToolRequest,
    ToolResult,
)

from .catalog import CATALOG, Context, Denied, Server, ToolSpec
from .ledger import Entry, Ledger

CHECK_SECONDS = 4.0

log = logging.getLogger(__name__)

type Emit = Callable[[UUID, str, int, dict[str, JsonValue]], None]
"""Caso, tipo, milisegundos y datos sin PIN, argumentos ni resultados."""


class Reply(Protocol):
    @property
    def is_error(self) -> bool: ...

    @property
    def structured_content(self) -> Any: ...


class Connection(Protocol):
    """Lo que la puerta usa de `mcp.Client`."""

    async def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> Reply: ...


class ServerFailure(RuntimeError):
    """El servidor respondió con un error técnico: vale la pena reintentar."""


class ToolGate:
    def __init__(
        self,
        pack: Pack,
        servers: Mapping[Server, Connection],
        ledger: Ledger,
        *,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        emit: Emit | None = None,
    ) -> None:
        self._pack = pack
        self._servers = servers
        self._ledger = ledger
        self._now = now
        self._emit = emit
        self._allowed = {item.role: set(item.tools) for item in pack.manifest.specialists}

    async def execute(self, request: ToolRequest, case: CaseFile) -> ToolResult:
        """Primera respuesta, dentro de `timeout_ms`. Nunca lanza por culpa del servidor."""
        started = perf_counter()
        entries = await self._ledger.entries(case.case_id)
        previous = next((e for e in entries if e.key == request.idempotency_key), None)
        try:
            spec, args = self._authorize(request, Context(case, self._pack, entries))
            fingerprint = "" if spec.secret else _fingerprint(args)
            if previous and previous.tool != request.tool:
                raise Denied("key_reused")
            done = previous is not None and previous.result.status in ("ok", "pending")
            if spec.writes and previous and done:
                if previous.fingerprint != fingerprint:
                    raise Denied("key_reused")
                if previous.result.status == "ok":
                    return previous.result
        except Denied as denied:
            result = ToolResult(status="denied", data=denied.data)
            self._report(case.case_id, request.tool, result, started)
            return result

        if spec.writes:
            args["idempotency_key"] = request.idempotency_key
        result = await self._run(request, spec, args, previous)
        entry = Entry(
            key=request.idempotency_key,
            tool=request.tool,
            requested_by=request.requested_by,
            fingerprint=fingerprint,
            result=result,
            updated_at=self._now(),
        )
        await self._ledger.put(case.case_id, entry)
        self._report(case.case_id, request.tool, result, started)
        return result

    async def check(self, case_id: UUID, operation_id: UUID) -> ToolCompletion | None:
        """Desenlace de una operación `pending`, o None si sigue en curso.

        La llama quien recibe el aviso de Twilio, o `wait` cada cierto tiempo.
        """
        started = perf_counter()
        entries = await self._ledger.entries(case_id)
        entry = next((e for e in entries if e.result.operation_id == operation_id), None)
        if entry is None:
            raise LookupError(f"operación desconocida: {operation_id}")
        if entry.result.status == "pending":
            try:
                async with asyncio.timeout(CHECK_SECONDS):
                    reply = await self._outcome(
                        entry.tool, entry.key, entry.result.data.get("order_number")
                    )
            except Exception as error:
                log.warning("comprobar %s falló: %s", entry.tool, type(error).__name__)
                reply = {"state": "pending"}  # Comprobar falló; el efecto puede estar bien.
            result = self._result(reply, entry.tool, entry.key, entry.result, 0)
            if result.status == "pending":
                assert result.expires_at
                if self._now() < result.expires_at:
                    return None
                result = ToolResult(
                    status="timeout", data={"reason": "no_answer"}, operation_id=operation_id
                )
            entry = entry.model_copy(update={"result": result, "updated_at": self._now()})
            await self._ledger.put(case_id, entry)
            self._report(case_id, entry.tool, result, started)
        return ToolCompletion(
            case_id=case_id,
            operation_id=operation_id,
            tool=entry.tool,
            completed_at=entry.updated_at,
            result=entry.result,
        )

    async def wait(self, case_id: UUID, operation_id: UUID, every: float = 1.0) -> ToolCompletion:
        while (completion := await self.check(case_id, operation_id)) is None:
            await asyncio.sleep(every)
        return completion

    async def actions(self, case_id: UUID) -> list[ActionRecord]:
        """Lo que va en `case.actions`. Lo negado no aparece: nunca salió de la puerta."""
        return [
            ActionRecord(
                tool=entry.tool,
                idempotency_key=entry.key,
                requested_by=entry.requested_by,
                status=entry.result.status,
                verified=entry.result.verified,
                operation_id=entry.result.operation_id,
                updated_at=entry.updated_at,
            )
            for entry in await self._ledger.entries(case_id)
        ]

    async def outcomes(self, case_id: UUID) -> list[ToolOutcome]:
        """Lo que va en `tool_results` del turno, en orden: el último resultado es el que vale."""
        return [
            ToolOutcome(tool=entry.tool, result=entry.result)
            for entry in await self._ledger.entries(case_id)
        ]

    def _authorize(self, request: ToolRequest, ctx: Context) -> tuple[ToolSpec, dict[str, Any]]:
        spec = CATALOG.get(request.tool)
        if spec is None or request.tool not in self._allowed.get(request.requested_by, set()):
            raise Denied("not_allowed")
        if request.case_id != ctx.case.case_id:
            raise Denied("other_case")
        if not request.idempotency_key.startswith(f"{request.case_id}:"):
            raise Denied("bad_key")
        filled = spec.fill(ctx)
        try:
            proposed = spec.args.model_validate(request.args)
        except ValidationError as error:
            # Solo nombres: el valor podría ser un PIN.
            names = sorted({str(item["loc"][0]) if item["loc"] else "" for item in error.errors()})
            raise Denied("invalid_args", fields=[name for name in names if name]) from None
        return spec, proposed.model_dump() | filled

    async def _run(
        self, request: ToolRequest, spec: ToolSpec, args: dict[str, Any], previous: Entry | None
    ) -> ToolResult:
        """Dos intentos caben en el mismo plazo. La llave evita que el segundo repita el efecto."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + request.timeout_ms / 1000
        last = 1 if spec.retry else 0
        failure = ToolResult(status="error")
        for attempt in range(last + 1):
            left = deadline - loop.time()
            try:
                async with asyncio.timeout(left if attempt == last else left / 2):
                    reply = await self._call(spec.server, request.tool, args)
                    if spec.writes and reply["state"] != "failed":
                        # Lo que vale es lo que quedó registrado, no lo que contestó la llamada.
                        reply = await self._outcome(
                            request.tool, request.idempotency_key, args.get("order_number")
                        )
            except TimeoutError:
                failure = ToolResult(
                    status="timeout", data={"reason": "no_response"}, retry_count=attempt
                )
            except Exception as error:
                # Solo el tipo: el mensaje podría traer datos de quien llama.
                log.warning("%s falló: %s", request.tool, type(error).__name__)
                failure = ToolResult(
                    status="error", data={"reason": "unavailable"}, retry_count=attempt
                )
            else:
                before = previous.result if previous else None
                return self._result(reply, request.tool, request.idempotency_key, before, attempt)
        return failure

    async def _call(self, server: Server, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        reply = await self._servers[server].call_tool(tool, args)
        content = reply.structured_content
        if reply.is_error or not isinstance(content, dict) or "state" not in content:
            raise ServerFailure(tool)
        return content

    async def _outcome(self, tool: str, key: str, order_number: Any = None) -> dict[str, Any]:
        """Pregunta al servidor qué quedó hecho de verdad."""
        if tool != "llamar_tecnico":
            return await self._call(CATALOG[tool].server, "comprobar", {"idempotency_key": key})
        # Que la llamada saliera no basta: cuenta la respuesta registrada en la orden.
        assigned = await self._call(
            "operations", "comprobar_asignacion", {"order_number": order_number}
        )
        if assigned["state"] == "pending":
            call = await self._call("telephony", "comprobar", {"idempotency_key": key})
            assigned = call if call["state"] == "failed" else assigned
        return assigned | {"order_number": order_number}

    def _result(
        self,
        reply: dict[str, Any],
        tool: str,
        key: str,
        previous: ToolResult | None,
        retries: int,
    ) -> ToolResult:
        data = {name: value for name, value in reply.items() if name != "state"}
        operation_id = previous.operation_id if previous else None
        match reply["state"]:
            case "done":
                return ToolResult(
                    status="ok",
                    verified=True,
                    data=data,
                    retry_count=retries,
                    operation_id=operation_id,
                )
            case "pending":
                return ToolResult(
                    status="pending",
                    data=data,
                    retry_count=retries,
                    operation_id=operation_id or uuid5(NAMESPACE_URL, key),
                    expires_at=(previous and previous.expires_at)
                    or self._now() + CATALOG[tool].wait,
                )
            case _:
                return ToolResult(
                    status="error", data=data, retry_count=retries, operation_id=operation_id
                )

    def _report(self, case_id: UUID, tool: str, result: ToolResult, started: float) -> None:
        if self._emit is None:
            return
        payload: dict[str, JsonValue] = {
            "tool": tool,
            "status": result.status,
            "verified": result.verified,
            "retry_count": result.retry_count,
            "reason": result.data.get("reason"),
        }
        self._emit(case_id, "tool_result", round((perf_counter() - started) * 1000), payload)


def _fingerprint(args: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(args, sort_keys=True).encode()).hexdigest()
