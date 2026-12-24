"""Qué voz habla, y por qué. Las reglas están en voices.yaml."""

from koro.contracts import Pack, VoiceChoice
from koro.contracts.common import Language, Role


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
