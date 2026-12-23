"""C1. Expediente: lo que KORO sabe de un caso, con un solo dueño por campo."""

from typing import Annotated, Any, Final, Literal, Self
from uuid import UUID

from pydantic import Field, model_validator

from .common import (
    Confidence,
    Contract,
    HandoffTarget,
    Language,
    Layer,
    NonEmpty,
    Pace,
    Role,
    Scalar,
    SchemaVersion,
    Slug,
    Timestamp,
    Urgency,
)
from .tools import ToolStatus

type TaskStatus = Literal["open", "verified_done", "handed_to_human", "abandoned"]


class WriteDenied(PermissionError):
    """Una capa intentó escribir un campo que no es suyo."""


class CallerRef(Contract):
    caller_id: NonEmpty = Field(description="Id interno, nunca el teléfono")
    phone_masked: Annotated[str, Field(pattern=r"^\*+\d{0,4}$")] | None = None


class Contact(Contract):
    """Una llamada, un hilo de SMS o una petición MCP. Un caso puede tener varios."""

    contact_id: UUID
    channel: Literal["voice_inbound", "voice_outbound", "sms", "mcp"]
    provider_sid: str | None = Field(default=None, description="CallSid o MessageSid de Twilio")
    started_at: Timestamp
    ended_at: Timestamp | None = None


class Branch(Contract):
    category: Slug
    subtype: Slug | None = None
    confidence: Confidence


class SafetyFlag(Contract):
    trigger_id: Slug
    detected_at: Timestamp


class FieldValue(Contract):
    value: Scalar
    source: Literal["caller", "tool", "history"]
    confirmed: bool = False


class ActionRecord(Contract):
    tool: Slug
    idempotency_key: NonEmpty
    requested_by: Role
    status: ToolStatus
    verified: bool = False
    operation_id: UUID | None = None
    updated_at: Timestamp

    @model_validator(mode="after")
    def _verified_is_ok(self) -> Self:
        if self.verified and self.status != "ok":
            raise ValueError("solo una acción ok puede estar verificada")
        return self


class Handoff(Contract):
    from_role: Role
    to: HandoffTarget
    approved: bool
    reason: NonEmpty
    at: Timestamp


class VoiceChoice(Contract):
    voice_id: NonEmpty
    pace: Pace = "medium"
    reason: NonEmpty = Field(description="Motivo visible en el panel")


class CaseFile(Contract):
    schema_version: SchemaVersion = "1.0"
    case_id: UUID
    pack_id: Slug
    pack_version: NonEmpty
    contacts: list[Contact] = Field(default_factory=list)
    caller: CallerRef
    language: Language
    verified: bool = Field(default=False, description="Verdadero solo tras el PIN")
    branch: Branch | None = None
    urgency: Urgency | None = None
    safety_flag: SafetyFlag | None = None
    fields: dict[str, FieldValue] = Field(default_factory=dict)
    actions: list[ActionRecord] = Field(default_factory=list)
    active_specialist: Role = "reception"
    voice: VoiceChoice
    handoffs: list[Handoff] = Field(default_factory=list)
    task_status: TaskStatus = "open"

    @property
    def effective_urgency(self) -> Urgency | None:
        """Seguridad gana siempre, diga lo que diga el clasificador."""
        return "emergency" if self.safety_flag else self.urgency

    @model_validator(mode="after")
    def _done_is_proven(self) -> Self:
        if self.task_status == "verified_done":
            if not any(action.verified for action in self.actions):
                raise ValueError("verified_done exige al menos una acción verificada")
            if any(action.status == "pending" for action in self.actions):
                raise ValueError("verified_done no admite acciones pendientes")
        return self

    def updated_by(self, layer: Layer, **changes: Any) -> "CaseFile":
        """Copia validada con los cambios de una capa, o WriteDenied si no es dueña."""
        for name in changes:
            if FIELD_OWNERS.get(name) != layer:
                raise WriteDenied(f"{layer} no puede escribir {name!r}")
        current = {name: getattr(self, name) for name in type(self).model_fields}
        return CaseFile.model_validate(current | changes)


FIELD_OWNERS: Final[dict[str, Layer]] = {
    "contacts": "runtime",
    "caller": "runtime",
    "language": "perception",
    "verified": "telephony",
    "branch": "understanding",
    "urgency": "understanding",
    "safety_flag": "safety",
    "fields": "specialist",
    "actions": "tools",
    "active_specialist": "director",
    "voice": "voice",
    "handoffs": "director",
    "task_status": "director",
}
"""Quién escribe cada campo. Los que faltan se fijan al crear el caso y no cambian."""
