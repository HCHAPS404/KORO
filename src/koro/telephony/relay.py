"""El protocolo de Conversation Relay, en los dos sentidos.

https://www.twilio.com/docs/voice/conversationrelay/websocket-messages
"""

import base64
import hashlib
import hmac
from collections.abc import Mapping
from typing import Annotated, Any, Final, Literal
from xml.etree import ElementTree as ET

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from koro.contracts import Pack
from koro.contracts.common import Language, Pace
from koro.voice import choose_voice

LOCALES: Final[dict[Language, str]] = {
    "es": "es-US",
    "en": "en-US",
    "fr": "fr-FR",
    "de": "de-DE",
    "ja": "ja-JP",
    "ru": "ru-RU",
    "ko": "ko-KR",
    "pl": "pl-PL",
    "no": "nb-NO",
    "zh": "cmn-CN",
}
TTS = "ElevenLabs"
STT = {"transcriptionProvider": "Deepgram", "speechModel": "nova-3-general"}


class _Message(BaseModel):
    # Twilio puede agregar campos: aquí lo desconocido se ignora, al revés que en los contratos.
    model_config = ConfigDict(extra="ignore")


class Setup(_Message):
    type: Literal["setup"]
    callSid: str
    sender: str = Field(default="", alias="from")
    to: str = ""


class Prompt(_Message):
    type: Literal["prompt"]
    voicePrompt: str = ""
    lang: str = ""
    last: bool = True


class Dtmf(_Message):
    type: Literal["dtmf"]
    digit: str


class Interrupt(_Message):
    type: Literal["interrupt"]
    utteranceUntilInterrupt: str = ""


class Problem(_Message):
    type: Literal["error"]
    description: str = ""


class Info(_Message):
    type: Literal["info"]
    name: str = ""
    value: Any = None

    @property
    def on(self) -> bool:
        return str(self.value).lower() in ("on", "true")


type Inbound = Annotated[
    Setup | Prompt | Dtmf | Interrupt | Problem | Info, Field(discriminator="type")
]
INBOUND: Final[TypeAdapter[Inbound]] = TypeAdapter(Inbound)


def text(token: str, *, last: bool, interruptible: bool = True) -> dict[str, Any]:
    message: dict[str, Any] = {"type": "text", "token": token, "last": last}
    return message if interruptible else message | {"interruptible": "none"}


def speak_as(language: Language, voice_id: str, pace: Pace = "medium") -> dict[str, Any]:
    """Vale para el texto que se mande después; lo que ya está sonando no cambia."""
    return {
        "type": "language",
        "ttsLanguage": LOCALES[language],
        "ttsProvider": TTS,
        "voice": _voice(voice_id, pace),
    }


def end(handoff_data: str = "") -> dict[str, Any]:
    """Sin datos, `/voice/after` cuelga."""
    return {"type": "end"} | ({"handoffData": handoff_data} if handoff_data else {})


def language_of(tag: str) -> str:
    """es-CO, es_US y es son lo mismo para KORO."""
    code = tag.replace("_", "-").split("-")[0].lower()
    return {"nb": "no", "nn": "no", "cmn": "zh"}.get(code, code)


def _voice(voice_id: str, pace: Pace = "medium") -> str:
    """v4 rechaza cualquier velocidad que no sea 1. Para hablar despacio, el modelo anterior:
    velocidad, estabilidad y parecido.
    https://www.twilio.com/docs/voice/conversationrelay/voice-configuration
    """
    return f"{voice_id}-flash_v2_5-0.85_0.5_0.75" if pace == "slow" else f"{voice_id}-v4"


def first_language(pack: Pack, wanted: Language) -> Language:
    """En cuál se saluda. Si el sector no lo habla, en el primero del paquete."""
    spoken = pack.manifest.languages
    return wanted if wanted in spoken else spoken[0]


def twiml(pack: Pack, url: str, action: str, greets_in: Language) -> str:
    """La respuesta a una llamada que entra: conecta el audio con nuestro WebSocket."""
    response = ET.Element("Response")
    connect = ET.SubElement(response, "Connect", action=action)
    relay = ET.SubElement(
        connect,
        "ConversationRelay",
        {
            "url": url,
            "ttsLanguage": LOCALES[first_language(pack, greets_in)],
            "transcriptionLanguage": "multi",
            "dtmfDetection": "true",
            "partialPrompts": "true",
            # Si el servidor se reinicia, Twilio guarda lo que se dijo y vuelve a conectar.
            "applicationReconnect": "true",
            # Decide si la persona terminó por lo que dijo, no solo por el silencio.
            "turnDetection": "true",
            # Cuándo habla cada uno: con eso se mide la espera.
            "events": "speaker-events",
            "interruptible": "any",
            # Durante el protocolo de seguridad nadie corta la frase, pero sí se escucha.
            "reportInputDuringAgentSpeech": "any",
        },
    )
    ET.SubElement(relay, "Language", {"code": "multi"} | STT)
    for language in pack.manifest.languages:
        voice = choose_voice(pack, "reception", language)
        ET.SubElement(
            relay,
            "Language",
            {"code": LOCALES[language], "ttsProvider": TTS, "voice": _voice(voice.voice_id)} | STT,
        )
    return ET.tostring(response, encoding="unicode", xml_declaration=True)


def after_twiml(human_number: str | None) -> str:
    """Al cerrar la sesión: marca a la persona de turno, si hay un número configurado."""
    response = ET.Element("Response")
    _person_or_hangup(response, human_number)
    return ET.tostring(response, encoding="unicode", xml_declaration=True)


SORRY: Final = {
    "off": {
        "es": "Este servicio no está disponible en este momento.",
        "en": "This service is not available right now.",
    },
    "busy": {
        "es": "Todas las líneas están ocupadas. Llama de nuevo en unos minutos.",
        "en": "All lines are busy. Please call back in a few minutes.",
    },
    "limit": {
        "es": "Ya se llegó al máximo de llamadas por hoy.",
        "en": "The maximum number of calls for today has been reached.",
    },
}
_DANGER = {
    "es": "Si hay una emergencia, llama al 911.",
    "en": "If this is an emergency, call 911.",
}


def sorry_twiml(why: Literal["off", "busy", "limit"], human_number: str | None) -> str:
    """No se abre la sesión, que es lo que cuesta. Si hay una persona de turno, se le pasa."""
    response = ET.Element("Response")
    for language, locale in (("en", "en-US"), ("es", "es-US")):
        say = ET.SubElement(response, "Say", language=locale)
        say.text = f"{SORRY[why][language]} {_DANGER[language]}"
    _person_or_hangup(response, human_number)
    return ET.tostring(response, encoding="unicode", xml_declaration=True)


def _person_or_hangup(response: ET.Element, human_number: str | None) -> None:
    if human_number:
        ET.SubElement(response, "Dial").text = human_number
    else:
        ET.SubElement(response, "Hangup")


def signed_by_twilio(token: str, url: str, params: Mapping[str, str], signature: str) -> bool:
    """https://www.twilio.com/docs/usage/security#validating-requests"""
    payload = url + "".join(name + params[name] for name in sorted(params))
    digest = hmac.new(token.encode(), payload.encode(), hashlib.sha1).digest()
    return hmac.compare_digest(base64.b64encode(digest), signature.encode())
