"""Los cinco contratos entre los dos frentes. Diseño y decisiones: specs/contracts.md."""

from .case import (
    FIELD_OWNERS,
    ActionRecord,
    Branch,
    CallerRef,
    CaseFile,
    Contact,
    FieldValue,
    Handoff,
    SafetyFlag,
    VoiceChoice,
    WriteDenied,
)
from .events import KoroEvent
from .pack import Pack, PackManifest
from .tools import ToolCompletion, ToolOutcome, ToolRequest, ToolResult, idempotency_key
from .turn import ActionProposal, FieldUpdate, NamedValue, TurnInput, TurnOutput, Utterance

__all__ = [
    "FIELD_OWNERS",
    "ActionProposal",
    "ActionRecord",
    "Branch",
    "CallerRef",
    "CaseFile",
    "Contact",
    "FieldUpdate",
    "FieldValue",
    "Handoff",
    "KoroEvent",
    "NamedValue",
    "Pack",
    "PackManifest",
    "SafetyFlag",
    "ToolCompletion",
    "ToolOutcome",
    "ToolRequest",
    "ToolResult",
    "TurnInput",
    "TurnOutput",
    "Utterance",
    "VoiceChoice",
    "WriteDenied",
    "idempotency_key",
]
