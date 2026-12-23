"""C5. Herramientas: todo efecto pasa por la puerta, nunca directo al servidor MCP."""

from typing import Literal, Self
from uuid import UUID

from pydantic import Field, JsonValue, model_validator

from .common import Contract, NonEmpty, Role, SchemaVersion, Slug, Timestamp

type ToolStatus = Literal["ok", "pending", "error", "timeout", "denied"]


def idempotency_key(case_id: UUID, manual_step: str, tool: str, item: str = "") -> str:
    """Misma acción, misma llave. `item` separa dos usos de una herramienta en un paso."""
    return ":".join(part for part in (str(case_id), manual_step, tool, item) if part)


class ToolRequest(Contract):
    """La arma el director; el modelo solo propone herramienta y argumentos."""

    schema_version: SchemaVersion = "1.0"
    case_id: UUID
    tool: Slug
    args: dict[str, JsonValue] = Field(default_factory=dict)
    idempotency_key: NonEmpty
    timeout_ms: int = Field(
        default=4000, gt=0, description="Plazo de la primera respuesta, no de toda la operación"
    )
    requested_by: Role


class ToolResult(Contract):
    """Primera respuesta. Lo que tarda (llamar al técnico) vuelve `pending`."""

    schema_version: SchemaVersion = "1.0"
    status: ToolStatus
    data: dict[str, JsonValue] = Field(default_factory=dict)
    verified: bool = Field(default=False, description="La puerta comprobó el efecto real")
    retry_count: int = Field(default=0, ge=0)
    filler_phrase_id: str | None = None
    operation_id: UUID | None = None
    expires_at: Timestamp | None = None

    @model_validator(mode="after")
    def _coherent(self) -> Self:
        if self.verified and self.status != "ok":
            raise ValueError("solo un resultado ok puede estar verificado")
        if self.status == "pending" and (self.operation_id is None or self.expires_at is None):
            raise ValueError("pending exige operation_id y expires_at")
        return self


class ToolOutcome(Contract):
    """Un resultado que la puerta ya entregó en este caso."""

    tool: Slug
    result: ToolResult


class ToolCompletion(Contract):
    """Aviso de que una operación `pending` terminó."""

    schema_version: SchemaVersion = "1.0"
    case_id: UUID
    operation_id: UUID
    tool: Slug
    completed_at: Timestamp
    result: ToolResult

    @model_validator(mode="after")
    def _final(self) -> Self:
        if self.result.status == "pending":
            raise ValueError("una operación completada no puede seguir pending")
        return self
