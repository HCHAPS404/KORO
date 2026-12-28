"""Qué voz habla, y por qué. Las reglas están en voices.yaml."""

import re
from dataclasses import dataclass
from typing import Literal

from koro.contracts import Pack, VoiceChoice
from koro.contracts.common import Language, Role

_SLOWER = re.compile(
    # “El agua baja más lento” no lo pide: tiene que hablar de hablar, o ser la frase entera.
    r"\b(?:habl|h[aá]bla|repit|rep[ií]te|dilo|d[ií]g)\w*[^.?!]{0,25}\b(?:despacio|lento)\b"
    r"|^\W*(?:por favor,? )?m[aá]s (?:despacio|lento)\b"
    r"|\bh[aá]bl\w+ (?:muy|tan|demasiado) r[aá]pido\b"
    r"|\b(?:no (?:te |le )?oigo bien|oigo mal|soy sord[oa])\b"
    r"|\b(?:speak|talk|say (?:it|that))\b[^.?!]{0,20}\b(?:slower|slowly)\b"
    r"|^\W*(?:(?:please|can you|could you)\W+)*slow down\b"
    r"|\b(?:talking|speaking|going) (?:too|so) fast\b"
    r"|\bhard of hearing\b|\b(?:can't|cannot) hear (?:you )?well\b",
    re.I,
)
_OTHER = re.compile(
    r"\b(?:otra voz|cambi\w+ (?:de|la|esa|tu) voz|(?:another|different|other) voice"
    r"|change (?:the|your) voice)\b",
    re.I,
)
ALONE = 9
"""Hasta estas palabras, la frase solo trae la petición."""


@dataclass(frozen=True)
class VoiceRequest:
    kind: Literal["slower", "other_voice"]
    alone: bool


def choose_voice(
    pack: Pack, role: Role, language: Language, situation: str = "default"
) -> VoiceChoice:
    """La regla de la situación, o la de siempre si no hay. `load_pack` ya exige la segunda."""
    rules = {
        rule.situation: rule
        for rule in pack.voices
        if rule.role == role and rule.language == language
    }
    rule = rules.get(situation) or rules["default"]
    return VoiceChoice(voice_id=rule.voice_id, pace=rule.pace, reason=rule.reason)


def another_voice(pack: Pack, language: Language, now: VoiceChoice) -> VoiceChoice:
    """La siguiente voz del paquete en ese idioma. Dura hasta que hable otro especialista."""
    ids = list(dict.fromkeys(rule.voice_id for rule in pack.voices if rule.language == language))
    at = ids.index(now.voice_id) if now.voice_id in ids else -1
    return VoiceChoice(
        voice_id=ids[(at + 1) % len(ids)], pace=now.pace, reason="La pidió quien llama"
    )


def voice_request(said: str) -> VoiceRequest | None:
    said = said.replace("’", "'")
    alone = len(said.split()) <= ALONE
    if _OTHER.search(said):
        return VoiceRequest("other_voice", alone)
    if _SLOWER.search(said):
        return VoiceRequest("slower", alone)
    return None
