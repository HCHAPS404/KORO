"""C2. Turno: qué recibe un especialista y qué puede devolver."""

from typing import Literal

from pydantic import Field

from .case import CaseFile
from .common import (
    Confidence,
    Contract,
    HandoffTarget,
    Language,
    NonEmpty,
    Role,
    Scalar,
    SchemaVersion,
    Slug,
    Timestamp,
)
from .tools import ToolOutcome

MAX_RECENT_TURNS = 6


class Utterance(Contract):
    speaker: Literal["caller", "koro"]
    role: Role | None = Field(default=None, description="Especialista, si habló KORO")
    text: str
    language: Language
    interrupted: bool = Field(default=False, description="text trae solo lo que sí sonó")
    at: Timestamp | None = None


class TurnInput(Contract):
    schema_version: SchemaVersion = "1.0"
    specialist: Role
    case: CaseFile
    manual_step: NonEmpty
    recent_turns: list[Utterance] = Field(max_length=MAX_RECENT_TURNS)
    summary: str = ""
    examples: list[Utterance] = Field(default_factory=list)
    tool_results: list[ToolOutcome] = Field(
        default_factory=list,
        description="Única fuente de horas, números y estados que el especialista puede decir",
    )
    allowed_tools: list[Slug]
    model_tier: Literal["fast", "capable"] = "fast"


class NamedValue(Contract):
    name: Slug
    value: Scalar


class ActionProposal(Contract):
    """El director la convierte en ToolRequest y pone llave, permisos y plazo."""

    tool: Slug
    args: list[NamedValue]


class FieldUpdate(Contract):
    """Dato oído en la llamada. El servidor le pone source='caller'."""

    name: Slug
    value: Scalar
    confirmed: bool


class TurnOutput(Contract):
    """Lo que escribe el modelo, en streaming y en este orden.

    El director valida la cabecera (confidence, handoff_request, action) antes de que
    suene `say`. Todos los campos son obligatorios para que el orden no cambie, y no hay
    `dict` libres porque la salida estructurada los devuelve vacíos sin avisar.
    """

    confidence: Confidence
    handoff_request: HandoffTarget | None
    action: ActionProposal | None
    say: str
    fields_filled: list[FieldUpdate]
    next_step: NonEmpty
