"""Qué entra al expediente y qué cuenta como confirmado. RF-09 y RF-11."""

import re

from koro.agreement import ORDERS, as_marks
from koro.contracts import CaseFile, FieldUpdate, Pack, Utterance
from koro.contracts.case import FieldValue
from koro.contracts.common import Scalar
from koro.guard.facts import plain
from koro.packs import case_fields

_EMPTY = {"sin_dato", "no_confirmada", "no_confirmado", "desconocido", "desconocida"}
_EMPTY |= {"unknown", "none", "null", "n/a", "na"}
_REFUSES = re.compile(
    r"^\W*(?:no|nope|nah|espera|espere|un momento|wait|hold on|cambia|mejor|actually"
    r"|non|nein|nie|nei|нет|attendez|moment|warten|czekaj|vent|подождите)\b"
    r"|^\W*(?:いいえ|いえ|違|待|아니|아뇨|잠깐|不|没有|等)"
)
_DENIES = re.compile(
    r"\b(?:no|nada|nadie|ningun\w*|ni|tampoco|sin|firme|bien|normal|not|nope|nah|none|nobody"
    r"|nothing|neither|never|without|firm|solid|fine|\w+n't"
    r"|non|pas|rien|personne|aucune?|nein|nicht|nichts|kein\w*|niemand|nie|nikt|zaden|zadn\w*|brak"
    r"|nei|ikke|ingen|ingenting|нет|не|никто|ничего|никак\w*)\b"
    r"|いいえ|いえ|ない|ません|無|아니|아뇨|없|안 |않|没|不|无"
)
_DOUBTS = re.compile(
    r"\bno (?:lo )?(?:se|sabria|estoy segur\w)\b|\bni idea\b"
    r"|\bno (?:clue|idea)\b|\b(?:don't|do not) know\b|\bnot (?:really )?sure\b"
    r"|\b(?:sais|suis) pas(?: sure?)?\b|\b(?:weiß|weiss) (?:ich )?(?:es )?nicht\b|\bnicht sicher\b"
    r"|\bnie (?:wiem|jestem pew\w+)|\bvet (?:jeg )?ikke\b|\bikke sikker\b|\bне (?:знаю|уверен\w*)"
    r"|[分わ]か?ら(?:ない|ん|りません)|[分わ]か?りません|知りません|모르|잘 모"
    r"|不太?(?:知道|清楚|确定)"
)
_YES = {"true": True, "si": True, "yes": True, "false": False, "no": False}
_YES |= dict.fromkeys(("oui", "ja", "tak", "да", "はい", "네", "예", "是"), True)
_YES |= dict.fromkeys(("non", "nein", "nie", "nei", "нет", "いいえ", "아니요", "否", "不是"), False)


def merge(
    pack: Pack, case: CaseFile, updates: list[FieldUpdate], recent: list[Utterance]
) -> dict[str, FieldValue]:
    """El expediente con lo oído en este turno.

    - Solo entran los datos de la plantilla del caso, con su tipo.
    - Lo que vino de una herramienta no lo cambia quien llama.
    - Con la orden creada, nada de lo anotado cambia: el expediente dice lo que salió en ella.
    - Que no hay peligro solo se anota si la persona lo negó, no porque no lo mencionó.
    - Un valor nuevo queda sin confirmar, aunque el modelo diga otra cosa: para confirmarlo
      KORO tuvo que leerlo antes y la persona tuvo que contestar.
    """
    known = {item.name: item.type for item in case_fields(pack, case)}
    risky = {item.name: item.danger for item in case_fields(pack, case) if item.danger}
    fields = dict(case.fields)
    answered = _answers_a_question(recent)
    ordered = any(item.tool in ORDERS and item.verified for item in case.actions)
    for update in updates:
        if update.name not in known:
            continue
        value = _typed(update.value, known[update.name])
        old = fields.get(update.name)
        danger = risky.get(update.name) if value is False and old is None else None
        if danger and not (_denied(recent) or _answered_about(pack, danger, recent)):
            continue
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


def _denied(recent: list[Utterance]) -> bool:
    """“Ni idea, no soy plomero” no niega nada: quien duda no contó que no haya peligro."""
    said = [plain(item.text) for item in recent if item.speaker == "caller"][-2:]
    return any(_DENIES.search(text) and not _DOUBTS.search(text) for text in said)


def _answered_about(pack: Pack, danger: str, recent: list[Utterance]) -> bool:
    """KORO preguntó por ese peligro y le contestaron sin dudar: “estoy en el acotamiento”."""
    if not _answers(recent) or _DOUBTS.search(plain(recent[-1].text)):
        return False
    asked = set(_words(recent[-2].text))
    phrases = next((item.phrases for item in pack.safety if item.id == danger), {})
    about = {
        word.strip("*")
        for listed in phrases.values()
        for phrase in listed
        for word in re.split(r"[\s_]+", plain(phrase))
        if len(word) > 3
    }
    return any(word.startswith(stem) for word in asked for stem in about if len(stem) > 3)


def _answers_a_question(recent: list[Utterance]) -> bool:
    return _answers(recent) and not _REFUSES.match(plain(recent[-1].text))


def _answers(recent: list[Utterance]) -> bool:
    if len(recent) < 2 or recent[-1].speaker != "caller":
        return False
    asked = recent[-2]
    return asked.speaker == "koro" and (asked.interrupted or "?" in as_marks(asked.text))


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
