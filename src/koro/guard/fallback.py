"""Lo que suena si ningún modelo dio una respuesta que pase. Solo dice lo comprobado."""

import re

from koro.agreement import ORDERS
from koro.contracts import TurnInput
from koro.contracts.common import HandoffTarget, Language

PHRASES: dict[str, dict[Language, str]] = {
    # El modelo vio un peligro que no está en safety.yaml: no hay frase propia de ese caso.
    "emergency": {
        "es": "Esto puede ser una emergencia. Si alguien corre peligro, llama al 911 ahora. "
        "Te paso con una persona.",
        "en": "This may be an emergency. If anyone is in danger, call 911 now. I'm connecting you "
        "to a person.",
    },
    "offer": {
        "es": "¿Quieres que te pase con una persona?",
        "en": "Would you like me to connect you to a person?",
    },
    "technician_pending": {
        "es": "Todavía espero la respuesta del técnico. Te aviso apenas confirme.",
        "en": "I'm still waiting for the technician to answer. I'll let you know once they do.",
    },
    "technician_failed": {
        "es": "El técnico de turno no contestó. Te paso con una persona para que siga con tu caso.",
        "en": "The on-call technician didn't answer. I'm passing you to a person who can take it "
        "from here.",
    },
    "order_failed": {
        "es": "No pude confirmar que tu solicitud quedara registrada. Te paso con una persona "
        "para que siga con tu caso.",
        "en": "I couldn't confirm that your request went through. I'm passing you to a person who "
        "can take it from here.",
    },
    "sms_failed": {
        "es": "El mensaje no se pudo entregar. Te paso con una persona para que te dé los datos.",
        "en": "The message couldn't be delivered. I'm passing you to a person who can give you the "
        "details.",
    },
    "pending": {
        "es": "Sigo en eso. Te digo cómo quedó apenas lo compruebe.",
        "en": "I'm still working on it. I'll tell you how it went once I've checked.",
    },
    "more": {
        "es": "¿Hay algo más que quieras contarme?",
        "en": "Is there anything else you'd like to tell me?",
    },
    "virtual": {
        "es": "Soy un asistente virtual, y sigo contigo. ¿Qué necesitas?",
        "en": "I'm a virtual assistant, and I'm still with you. What do you need?",
    },
    "repeat": {
        "es": "Perdona, quiero estar seguro de entenderte. ¿Me lo repites, por favor?",
        "en": "Sorry, I want to be sure I understood you. Could you say that again, please?",
        "fr": "Pardon, je veux être sûr de bien comprendre. Pouvez-vous répéter, s'il vous plaît ?",
        "de": "Entschuldigung, ich möchte Sie richtig verstehen. Können Sie das bitte wiederholen?",
        "ja": "申し訳ありません。正しく理解したいので、もう一度お願いできますか？",
        "ru": "Простите, я хочу правильно вас понять. Повторите, пожалуйста.",
        "ko": "죄송합니다. 정확히 이해하고 싶습니다. 다시 말씀해 주시겠어요?",
        "pl": "Przepraszam, chcę dobrze zrozumieć. Czy może Pan lub Pani powtórzyć?",
        "no": "Beklager, jeg vil være sikker på at jeg forstår. Kan du gjenta det?",
        "zh": "抱歉，我想确认我理解正确。请您再说一遍，好吗？",
    },
}
"""Solo es y en están revisadas; las demás esperan a un hablante nativo (CA-07)."""


def emergency(turn: TurnInput) -> str:
    """Vacío si no hay frase en ese idioma: ahí decide el protocolo de seguridad."""
    return PHRASES["emergency"].get(turn.case.language, "")


def offer(turn: TurnInput, said: str) -> str:
    """Pregunta en lugar de “te paso con una persona”. Vacío si anunciaba a otro especialista."""
    if not re.search(r"\b(person|persona|alguien|someone|human|humano)\b", said, re.I):
        return ""
    return PHRASES["offer"].get(turn.case.language, "")


def fallback(turn: TurnInput, reasons: tuple[str, ...]) -> tuple[str, HandoffTarget | None]:
    last = {item.tool: item.result.status for item in turn.tool_results}
    call = last.get("llamar_tecnico")
    if "claims_human" in reasons:
        key = "virtual"
    elif turn.specialist == "technician_outbound":
        key = "repeat"
    elif any(last.get(tool) in ("error", "timeout") for tool in ORDERS):
        key = "order_failed"
    elif call == "pending":
        key = "technician_pending"
    elif call in ("error", "timeout"):
        key = "technician_failed"
    elif turn.specialist in ("dispatch", "registry") and last.get("enviar_sms") in (
        "error",
        "timeout",
    ):
        key = "sms_failed"
    elif "pending" in last.values():
        key = "pending"
    elif reasons == ("needs_person",):
        key = "offer"
    elif turn.recent_turns and turn.recent_turns[-1].speaker == "koro":
        key = "more"  # Nadie dijo nada nuevo: pedir que repita no tiene sentido.
    else:
        key = "repeat"
    phrases = PHRASES[key]
    if turn.case.language not in phrases:
        key, phrases = "repeat", PHRASES["repeat"]
    return phrases[turn.case.language], "human" if key.endswith("_failed") else None
