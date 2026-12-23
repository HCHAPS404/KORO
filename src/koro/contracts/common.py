"""Tipos que comparten los cinco contratos."""

from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

type SchemaVersion = Literal["1.0"]

type Language = Literal["es", "en", "fr", "de", "ja", "ru", "ko", "pl", "no", "zh"]
"""Los 10 idiomas de KORO. Percepción reduce variantes como es-CO a su idioma."""

type Layer = Literal[
    "runtime",
    "perception",
    "safety",
    "understanding",
    "director",
    "specialist",
    "guard",
    "memory",
    "tools",
    "voice",
    "telephony",
]

type Role = Literal["reception", "dispatch", "agenda", "registry", "safety", "technician_outbound"]
type HandoffTarget = Literal["dispatch", "agenda", "registry", "safety", "human"]
type Urgency = Literal["emergency", "urgent", "routine"]
type Pace = Literal["slow", "medium", "fast"]

type Scalar = str | int | float | bool
type Slug = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$")]
type NonEmpty = Annotated[str, Field(min_length=1)]
type Confidence = Annotated[float, Field(ge=0, le=1)]
type Timestamp = AwareDatetime


class Contract(BaseModel):
    """Base estricta: un campo desconocido es un error, no se ignora."""

    model_config = ConfigDict(extra="forbid")
