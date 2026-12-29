"""Filtro de entrada: lo secreto no llega al modelo ni se guarda."""

import re

from koro.contracts import TurnInput
from koro.contracts.common import Language

from .facts import NUMBER_WORDS, in_digits, plain

HIDDEN = "[número oculto]"

_WORD = re.compile(r"\w+")
_SECRET = re.compile(
    r"\b(?:pin|clave|contrasena|codigo|password|passcode|code|seguro social|social security|"
    r"tarjeta|card|cvv|carte|mot de passe|karte|passwort|karta|haslo|kod|kode|kort|passord"
    r"|карт\w*|парол\w*|код|пин)\b|暗証|カート|ハスワート|비밀번호|카드|密码|卡号|银行卡"
)


def _words(text: str) -> frozenset[str]:
    return frozenset(text.split())


# Las cifras en los otros idiomas, solo para taparlas. Sin revisar: specs/pending.md, N-2.
_ABROAD: dict[Language, frozenset[str]] = {
    "fr": _words("zero un deux trois quatre cinq six sept huit neuf"),
    "de": _words("null eins zwei zwo drei vier funf sechs sieben acht neun"),
    "pl": _words("zero jeden dwa trzy cztery piec szesc siedem osiem dziewiec"),
    "no": _words("null en ett to tre fire fem seks sju syv atte ni"),
    "ru": _words("ноль один два три четыре пять шесть семь восемь девять"),
}
_SIGNS: dict[Language, str] = {
    "ja": "〇零一二三四五六七八九",
    "zh": "〇零幺一二两三四五六七八九",
    "ko": "공영일이삼사오육륙칠팔구",
}
_JOINS = {"y", "and"}
_ORDER = re.compile(r"(?:\b[a-z]-|\b(?:orden|order)(?: (?:numero|number|es|is))? )$")


def mask(text: str, *, expects_pin: bool = False, language: Language = "es") -> str:
    """Tapa un PIN, una tarjeta o un teléfono dichos en cifras o en palabras.

    Siete cifras o más se tapan siempre; cuatro o más, si se habla de un PIN o una clave.
    """
    least = 4 if expects_pin or _SECRET.search(plain(text)) else 7
    if signs := _SIGNS.get(language):
        text = re.sub(rf"[{signs}](?:[\s、,，.-]*[{signs}]){{{least - 1},}}", HIDDEN, text)
    abroad = _ABROAD.get(language, frozenset())
    out, last = [], 0
    for start, end in _runs(text, abroad):
        order = _ORDER.search(plain(text[:start]))
        if not order and _digits(text[start:end], abroad) >= least:
            out += [text[last:start], HIDDEN]
            last = end
    return "".join(out) + text[last:]


def masked(turn: TurnInput) -> TurnInput:
    """El turno con todo lo que dijo la persona ya filtrado."""
    turns, asked = [], turn.manual_step == "verify"
    for item in turn.recent_turns:
        if item.speaker == "caller":
            said = mask(item.text, expects_pin=asked, language=item.language)
            item = item.model_copy(update={"text": said})
        turns.append(item)
    return turn.model_copy(
        update={"recent_turns": turns, "summary": mask(turn.summary, language=turn.case.language)}
    )


def _digits(text: str, abroad: frozenset[str]) -> int:
    words = _WORD.findall(plain(text))
    there = sum(len(word) if word.isdigit() else word in abroad for word in words)
    return max(there, len(re.sub(r"\D", "", in_digits(text))))


def _runs(text: str, abroad: frozenset[str]) -> list[tuple[int, int]]:
    """Tramos de números seguidos: “24 68”, “dos cuatro seis ocho”, “555-123-4567”."""
    runs: list[tuple[int, int]] = []
    start = end = -1
    for word in _WORD.finditer(text):
        said = plain(word[0])
        number = said.isdigit() or said in NUMBER_WORDS or said in abroad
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
