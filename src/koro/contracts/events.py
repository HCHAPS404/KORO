"""C3. Eventos: un solo sobre para el panel, el evaluador y Langfuse."""

import re
from uuid import UUID

from pydantic import Field, JsonValue, field_validator

from .common import Contract, Layer, NonEmpty, SchemaVersion, Slug, Timestamp

_PHONE = re.compile(r"\+\d{8,15}\b")


def _has_phone(value: JsonValue) -> bool:
    if isinstance(value, str):
        return _PHONE.search(value) is not None
    if isinstance(value, list):
        return any(_has_phone(item) for item in value)
    if isinstance(value, dict):
        return any(_has_phone(key) or _has_phone(item) for key, item in value.items())
    return False


class KoroEvent(Contract):
    schema_version: SchemaVersion = "1.0"
    event_id: UUID
    case_id: UUID
    contact_id: UUID | None = None
    turn: int = Field(ge=0)
    ts: Timestamp
    layer: Layer
    kind: Slug
    latency_ms: int | None = Field(default=None, ge=0)
    payload: dict[str, JsonValue] = Field(default_factory=dict)
    pack_version: NonEmpty

    @field_validator("payload")
    @classmethod
    def _no_phone(cls, payload: dict[str, JsonValue]) -> dict[str, JsonValue]:
        """Última red para teléfonos. Nombres y direcciones los enmascara quien emite."""
        if _has_phone(payload):
            raise ValueError("el payload trae un teléfono sin enmascarar")
        return payload
