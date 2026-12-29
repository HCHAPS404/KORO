"""Frases fijas del director, para cuando no hay modelo o no conviene esperarlo.

No son de un sector. Las de peligro no están aquí: son las aprobadas de safety.yaml.
"""

import re
from typing import Final, Literal

from koro.contracts.common import Language

type Phrase = Literal[
    "hold",
    "repeat",
    "back",
    "ask_pin",
    "to_human",
    "no_human",
    "danger_check",
    "time_limit",
    "call_later",
    "goodbye",
    "slower",
    "other_voice",
]

PHRASES: Final[dict[Phrase, dict[Language, str]]] = {
    "hold": {
        "es": "Sigo aquí contigo, no cuelgues.",
        "en": "I'm still here with you, please stay on the line.",
    },
    "repeat": {
        "es": "Perdona, tuve un problema. ¿Me lo repites?",
        "en": "Sorry, I had a problem. Could you say that again?",
    },
    "back": {
        "es": "Perdona, se cortó un momento. Ya estoy aquí.",
        "en": "Sorry, we got cut off for a moment. I'm back.",
    },
    "ask_pin": {
        "es": "Antes de seguir, marca tu PIN en el teclado del teléfono.",
        "en": "Before we go on, please enter your PIN on the phone keypad.",
    },
    "to_human": {
        "es": "Te paso con una persona. No cuelgues.",
        "en": "I'm connecting you to a person. Please stay on the line.",
    },
    "no_human": {
        "es": "Ahora mismo nadie contesta, pero sigo contigo. ¿Quieres que lo intente otra vez?",
        "en": "No one is picking up right now, but I'm still with you. Should I try again?",
    },
    "time_limit": {
        "es": "Llegamos al tiempo máximo de esta llamada. Te paso con una persona, no cuelgues.",
        "en": "We've reached the time limit for this call. I'm connecting you to a person, please "
        "stay on the line.",
    },
    "call_later": {
        "es": "Ahora mismo nadie contesta. Vuelve a llamar en unos minutos, por favor. Si hay "
        "peligro, llama al 911.",
        "en": "No one is picking up right now. Please call back in a few minutes. If anyone is in "
        "danger, call 911.",
    },
    "goodbye": {
        "es": "Llegamos al tiempo máximo de esta llamada. Tu caso ya quedó listo. Gracias por "
        "llamar.",
        "en": "We've reached the time limit for this call. Your case is all set. Thanks for "
        "calling.",
    },
    "slower": {"es": "Claro, te hablo más despacio.", "en": "Of course, I'll slow down."},
    "other_voice": {"es": "Claro, ¿así me oyes mejor?", "en": "Of course. Is this voice better?"},
    "danger_check": {
        "es": "Antes de seguir, ¿hay alguien en peligro, o hay gas, humo o fuego ahora mismo?",
        "en": "Before we go on, is anyone in danger, or is there gas, smoke or fire right now?",
    },
}

FILLERS: Final[dict[Language, tuple[str, ...]]] = {
    "es": ("Un momento.", "Déjame revisar.", "Dame un segundo."),
    "en": ("One moment.", "Let me check.", "Just a second."),
}
"""Mientras llega la respuesta. Se turnan para no sonar a máquina."""

_NO = re.compile(r"^\W*(no|nop|nope|nah|para nada|nadie|not at all|nobody|no one)\b", re.I)
_UNSURE = re.compile(r"\b(no (lo )?s[eé]|no estoy segur\w|not sure|don'?t know|no idea)\b", re.I)


def phrase(name: Phrase, language: Language) -> str:
    options = PHRASES[name]
    return options.get(language) or options["en"]


def filler(language: Language, count: int) -> str:
    options = FILLERS.get(language) or FILLERS["en"]
    return options[count % len(options)]


def is_filler(text: str) -> bool:
    return any(text.strip() in options for options in FILLERS.values())


def clearly_no(said: str) -> bool:
    """En la duda no es un no: ante un posible peligro gana el protocolo."""
    return bool(_NO.search(said)) and not _UNSURE.search(said)
