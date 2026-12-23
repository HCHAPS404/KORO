"""Frases que no necesitan modelo: suenan sin esperar a nadie."""

import re

from koro.contracts import TurnInput, TurnOutput

_STEP = re.compile(r"^### (\w+)$(.*?)(?=^##|\Z)", re.M | re.S)
_FIXED = re.compile(r"^Frase fija:\n\n((?:- .+\n?(?:  .+\n?)*)+)", re.M)
_LINE = re.compile(r"^- (\w+): “([^”]+)”", re.M)


def fixed_phrases(manual: str) -> dict[str, dict[str, str]]:
    """Paso y luego idioma. En el manual van bajo la línea “Frase fija:”."""
    found = {}
    for step, body in _STEP.findall(manual):
        if block := _FIXED.search(body):
            found[step] = {lang: " ".join(text.split()) for lang, text in _LINE.findall(block[1])}
    return found


def fixed_output(turn: TurnInput, phrases: dict[str, dict[str, str]]) -> TurnOutput | None:
    """La frase del paso, solo si no hay nada nuevo de quien llama por responder."""
    say = phrases.get(turn.manual_step, {}).get(turn.case.language)
    if say is None:
        return None
    if turn.recent_turns:
        # A mitad de llamada solo hay una: pedir el PIN tras buscar el número.
        last = turn.tool_results[-1] if turn.tool_results else None
        known = last and last.tool == "buscar_cliente" and last.result.data.get("known") is True
        spoken = turn.recent_turns[-1].speaker == "caller"
        if not known or spoken or turn.case.verified or turn.recent_turns[-1].text == say:
            return None
    return TurnOutput(
        confidence=1,
        handoff_request=None,
        action=None,
        say=say,
        fields_filled=[],
        next_step="understand" if turn.manual_step == "greet" else turn.manual_step,
    )
