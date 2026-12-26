"""Qué entra al expediente y qué cuenta como confirmado. RF-09 y RF-11."""

import re

from koro.agreement import ORDERS
from koro.contracts import CaseFile, FieldUpdate, Pack, Utterance
from koro.contracts.case import FieldValue
from koro.contracts.common import Scalar
from koro.guard.facts import plain
from koro.packs import case_fields

_EMPTY = {"sin_dato", "no_confirmada", "no_confirmado", "desconocido", "desconocida"}
_EMPTY |= {"unknown", "none", "null", "n/a", "na"}
_REFUSES = re.compile(
    r"^\W*(?:no|nope|nah|espera|espere|un momento|wait|hold on|cambia|mejor|actually)\b"
)
_YES = {"true": True, "si": True, "yes": True, "false": False, "no": False}


def merge(
    pack: Pack, case: CaseFile, updates: list[FieldUpdate], recent: list[Utterance]
) -> dict[str, FieldValue]:
    """El expediente con lo oído en este turno.

    - Solo entran los datos de la plantilla del caso, con su tipo.
    - Lo que vino de una herramienta no lo cambia quien llama.
    - Con la orden creada, nada de lo anotado cambia: el expediente dice lo que salió en ella.
    - Un valor nuevo queda sin confirmar, aunque el modelo diga otra cosa: para confirmarlo
      KORO tuvo que leerlo antes y la persona tuvo que contestar.
    """
    known = {item.name: item.type for item in case_fields(pack, case)}
    fields = dict(case.fields)
    answered = _answers_a_question(recent)
    ordered = any(item.tool in ORDERS and item.verified for item in case.actions)
    for update in updates:
        if update.name not in known:
            continue
        value = _typed(update.value, known[update.name])
        old = fields.get(update.name)
        if value is None or (old and (old.source == "tool" or ordered)):
            continue
        if old and _same(old.value, value):
            confirmed = old.confirmed or (update.confirmed and answered)
            fields[update.name] = old.model_copy(update={"confirmed": confirmed})
        elif not (old and update.confirmed and _alike(old.value, value)):
            fields[update.name] = FieldValue(value=value, source="caller")
        elif answered:
            # Confirma con otras palabras: vale lo que ya estaba escrito.
            fields[update.name] = old.model_copy(update={"confirmed": True})
    return fields


def _answers_a_question(recent: list[Utterance]) -> bool:
    if len(recent) < 2 or recent[-1].speaker != "caller":
        return False
    asked = recent[-2]
    return (
        asked.speaker == "koro"
        and (asked.interrupted or "?" in asked.text.replace("？", "?"))
        and not _REFUSES.match(plain(recent[-1].text))
    )


def _typed(value: Scalar, kind: str) -> Scalar | None:
    """El valor con el tipo de la plantilla, o None si no sirve."""
    if kind == "boolean":
        return value if isinstance(value, bool) else _YES.get(plain(str(value)).strip())
    if kind in ("integer", "number"):
        try:
            number = float(value)
        except ValueError:
            return None
        return int(number) if number.is_integer() else (None if kind == "integer" else number)
    text = " ".join(str(value).split())
    return None if not text or plain(text) in _EMPTY else text


def _same(old: Scalar, new: Scalar) -> bool:
    if isinstance(old, str) and isinstance(new, str):
        return _words(old) == _words(new)
    return old == new


def _alike(old: Scalar, new: Scalar) -> bool:
    if not (isinstance(old, str) and isinstance(new, str)):
        return False
    a, b = set(_words(old)), set(_words(new))
    # Con cifras o códigos no basta parecerse.
    if any(char.isdigit() for char in old + new):
        return False
    return len(a & b) * 2 >= max(len(a), len(b))


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", plain(text))
