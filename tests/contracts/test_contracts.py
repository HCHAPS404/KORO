from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest
from pydantic import ValidationError

from koro.contracts import (
    FIELD_OWNERS,
    ActionRecord,
    CallerRef,
    CaseFile,
    KoroEvent,
    Pack,
    SafetyFlag,
    ToolCompletion,
    ToolResult,
    TurnInput,
    TurnOutput,
    Utterance,
    VoiceChoice,
    WriteDenied,
    idempotency_key,
)

NOW = datetime(2027, 1, 4, 12, 0, tzinfo=UTC)


def make_case(**changes: Any) -> CaseFile:
    data: dict[str, Any] = {
        "case_id": uuid4(),
        "pack_id": "buildings",
        "pack_version": "0.1.0",
        "caller": CallerRef(caller_id="c_1", phone_masked="*****0142"),
        "language": "es",
        "voice": VoiceChoice(voice_id="v_1", reason="voz de partida"),
    }
    return CaseFile.model_validate(data | changes)


def action(**changes: Any) -> ActionRecord:
    data: dict[str, Any] = {
        "tool": "crear_orden",
        "idempotency_key": "k",
        "requested_by": "dispatch",
        "status": "ok",
        "verified": True,
        "updated_at": NOW,
    }
    return ActionRecord.model_validate(data | changes)


# C1


def test_case_exists_without_a_call_and_round_trips() -> None:
    case = make_case()
    assert case.contacts == []
    assert CaseFile.model_validate_json(case.model_dump_json()) == case


def test_only_the_owner_writes_a_field() -> None:
    case = make_case()
    assert case.updated_by("telephony", verified=True).verified
    assert not case.verified
    with pytest.raises(WriteDenied):
        case.updated_by("specialist", verified=True)


def test_identity_fields_never_change() -> None:
    with pytest.raises(WriteDenied):
        make_case().updated_by("runtime", case_id=uuid4())


def test_updates_are_validated() -> None:
    with pytest.raises(ValidationError):
        make_case().updated_by("perception", language="it")


def test_owners_name_real_fields() -> None:
    assert FIELD_OWNERS.keys() <= CaseFile.model_fields.keys()


def test_safety_beats_the_classifier() -> None:
    case = make_case(urgency="routine").updated_by(
        "safety", safety_flag=SafetyFlag(trigger_id="gas", detected_at=NOW)
    )
    assert case.effective_urgency == "emergency"


@pytest.mark.parametrize(
    "actions",
    [
        [],
        [action(verified=False)],
        [action(), action(tool="llamar_tecnico", status="pending", verified=False)],
    ],
)
def test_done_needs_proof(actions: list[ActionRecord]) -> None:
    with pytest.raises(ValidationError):
        make_case(actions=actions).updated_by("director", task_status="verified_done")


def test_done_with_proof() -> None:
    case = make_case(actions=[action()]).updated_by("director", task_status="verified_done")
    assert case.task_status == "verified_done"


def test_full_phone_is_rejected() -> None:
    with pytest.raises(ValidationError):
        CallerRef(caller_id="c_1", phone_masked="+15005550006")


# C2


def test_turn_output_validates_before_speaking() -> None:
    order = list(TurnOutput.model_fields)
    for name in ("confidence", "handoff_request", "action"):
        assert order.index(name) < order.index("say")


def free_objects(node: Any) -> list[Any]:
    """Objetos del esquema que no cierran sus propiedades."""
    if isinstance(node, list):
        return [found for item in node for found in free_objects(item)]
    if not isinstance(node, dict):
        return []
    is_free = node.get("type") == "object" and node.get("additionalProperties") is not False
    return ([node] if is_free else []) + [f for item in node.values() for f in free_objects(item)]


def test_turn_output_suits_structured_outputs() -> None:
    schema = TurnOutput.model_json_schema()
    assert schema["required"] == list(TurnOutput.model_fields)
    assert free_objects(schema) == []
    assert free_objects(CaseFile.model_json_schema()), "el detector debe ver los dict libres"


def test_turn_input_keeps_six_turns() -> None:
    turn = Utterance(speaker="caller", text="hola", language="es")
    with pytest.raises(ValidationError):
        TurnInput(
            specialist="dispatch",
            case=make_case(),
            manual_step="s1",
            recent_turns=[turn] * 7,
            allowed_tools=[],
        )


# C3


def event(payload: dict[str, Any]) -> KoroEvent:
    return KoroEvent(
        event_id=uuid4(),
        case_id=uuid4(),
        turn=1,
        ts=NOW,
        layer="director",
        kind="handoff_approved",
        payload=payload,
        pack_version="0.1.0",
    )


def test_event_rejects_nested_phone() -> None:
    with pytest.raises(ValidationError):
        event({"sms": [{"to": "+15005550006"}]})


def test_event_accepts_masked_data() -> None:
    assert event({"to": "*****0006", "at": NOW.isoformat()}).payload["to"] == "*****0006"


# C4


def pack_data() -> dict[str, Any]:
    dispatch = {
        "role": "dispatch",
        "display_name": "Marco",
        "manual": "dispatch.md",
        "tools": ["crear_orden"],
    }
    leaf = {
        "id": "ceiling_leak",
        "label": "Fuga en el techo",
        "urgency": "urgent",
        "template": "leak",
        "required_actions": ["crear_orden"],
    }
    return {
        "manifest": {
            "id": "buildings",
            "version": "0.1.0",
            "tier": "deep",
            "timezone": "America/New_York",
            "languages": ["es", "en"],
            "specialists": [
                {"role": "reception", "display_name": "Sol", "manual": "reception.md"},
                dispatch,
                {"role": "safety", "display_name": "Protocolo", "manual": "safety.md"},
            ],
        },
        "tree": [{"id": "water", "label": "Agua", "leaves": [leaf]}],
        "templates": [{"id": "leak", "fields": [{"name": "unit", "type": "string"}]}],
        "safety": [
            {
                "id": "gas",
                "phrases": {"es": ["huele a gas"]},
                "say": {"es": "Sal ya del edificio.", "en": "Leave the building now."},
            }
        ],
        "voices": [],
        "transitions": [{"from_role": "reception", "to": "dispatch"}],
    }


def test_valid_pack() -> None:
    assert Pack.model_validate(pack_data()).manifest.id == "buildings"


def test_pack_reports_broken_references() -> None:
    data = pack_data()
    leaf = data["tree"][0]["leaves"][0]
    leaf["template"] = "missing"
    leaf["required_actions"] = ["volar"]
    data["transitions"].append({"from_role": "reception", "to": "agenda"})
    with pytest.raises(ValidationError) as error:
        Pack.model_validate(data)
    message = error.value.errors()[0]["msg"]
    assert all(part in message for part in ("missing", "volar", "agenda"))


def test_pack_requires_an_answer_to_danger_in_every_language() -> None:
    data = pack_data()
    del data["safety"][0]["say"]["en"]
    with pytest.raises(ValidationError, match="seguridad gas: falta qué decir en en"):
        Pack.model_validate(data)


def test_pack_requires_safety_role() -> None:
    data = pack_data()
    data["manifest"]["specialists"].pop()
    with pytest.raises(ValidationError, match="falta el especialista safety"):
        Pack.model_validate(data)


# C5


def test_slow_tool_goes_pending_then_completes() -> None:
    operation = uuid4()
    first = ToolResult(status="pending", operation_id=operation, expires_at=NOW)
    done = ToolCompletion(
        case_id=uuid4(),
        operation_id=operation,
        tool="llamar_tecnico",
        completed_at=NOW,
        result=ToolResult(status="ok", verified=True, data={"eta": "21:30"}),
    )
    assert not first.verified
    assert done.result.verified


@pytest.mark.parametrize(
    "data", [{"status": "pending"}, {"status": "timeout", "verified": True}, {"status": "listo"}]
)
def test_incoherent_results_are_rejected(data: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        ToolResult.model_validate(data)


def test_idempotency_key_is_stable_and_specific() -> None:
    case_id = uuid4()
    key = idempotency_key(case_id, "s3", "enviar_sms", "tenant")
    assert key == idempotency_key(case_id, "s3", "enviar_sms", "tenant")
    assert key != idempotency_key(case_id, "s3", "enviar_sms", "technician")
