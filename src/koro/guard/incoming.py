"""Filtro de entrada: lo secreto no llega al modelo ni se guarda."""

import re

from koro.contracts import TurnInput

from .facts import NUMBER_WORDS, in_digits, plain

HIDDEN = "[número oculto]"

_WORD = re.compile(r"\w+")
_SECRET = re.compile(
    r"\b(?:pin|clave|contrasena|codigo|password|passcode|code|seguro social|social security|"
    r"tarjeta|card|cvv)\b"
)
_JOINS = {"y", "and"}
_ORDER = re.compile(r"(?:\b[a-z]-|\b(?:orden|order)(?: (?:numero|number|es|is))? )$")


def mask(text: str, *, expects_pin: bool = False) -> str:
    """Tapa un PIN, una tarjeta o un teléfono dichos en cifras o en palabras.

    Siete cifras o más se tapan siempre; cuatro o más, si se habla de un PIN o una clave.
    """
    least = 4 if expects_pin or _SECRET.search(plain(text)) else 7
    out, last = [], 0
    for start, end in _runs(text):
        order = _ORDER.search(plain(text[:start]))
        if not order and len(re.sub(r"\D", "", in_digits(text[start:end]))) >= least:
            out += [text[last:start], HIDDEN]
            last = end
    return "".join(out) + text[last:]


def masked(turn: TurnInput) -> TurnInput:
    """El turno con todo lo que dijo la persona ya filtrado."""
    turns, asked = [], turn.manual_step == "verify"
    for item in turn.recent_turns:
        if item.speaker == "caller":
            item = item.model_copy(update={"text": mask(item.text, expects_pin=asked)})
        turns.append(item)
    return turn.model_copy(update={"recent_turns": turns, "summary": mask(turn.summary)})


def _runs(text: str) -> list[tuple[int, int]]:
    """Tramos de números seguidos: “24 68”, “dos cuatro seis ocho”, “555-123-4567”."""
    runs: list[tuple[int, int]] = []
    start = end = -1
    for word in _WORD.finditer(text):
        said = plain(word[0])
        number = said.isdigit() or said in NUMBER_WORDS
        close = start >= 0 and re.fullmatch(
            r"[\s,.()+-]*(?:(?:y|and)\s+)?", text[end : word.start()], re.I
        )
        if number:
            if close:
                end = word.end()
            else:
                if start >= 0:
                    runs.append((start, end))
                start, end = word.span()
        elif not (said in _JOINS and close):
            if start >= 0:
                runs.append((start, end))
            start = -1
    if start >= 0:
        runs.append((start, end))
    return runs
