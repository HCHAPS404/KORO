"""Horas, fechas y números de un texto, dichos en cifras o en palabras, en español e inglés."""

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

_ONES = {
    "es": "cero uno dos tres cuatro cinco seis siete ocho nueve diez once doce trece catorce "
    "quince dieciseis diecisiete dieciocho diecinueve veinte veintiuno veintidos veintitres "
    "veinticuatro veinticinco veintiseis veintisiete veintiocho veintinueve",
    "en": "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
    "fifteen sixteen seventeen eighteen nineteen",
}
_TENS = {
    "es": "treinta cuarenta cincuenta sesenta setenta ochenta noventa",
    "en": "twenty thirty forty fifty sixty seventy eighty ninety",
}
_WORDS = {w: i for text in _ONES.values() for i, w in enumerate(text.split())}
_WORDS |= {w: 10 * i for i, w in enumerate(_TENS["es"].split(), 3)}
_WORDS |= {w: 10 * i for i, w in enumerate(_TENS["en"].split(), 2)}
_WORDS |= {"cien": 100, "ciento": 100, "oh": 0}


def _listed(words: str, start: int = 0) -> dict[str, int]:
    return {word: i for i, word in enumerate(words.split(), start)}


_WORDS |= {
    word: 100 * i
    for word, i in _listed(
        "doscientos trescientos cuatrocientos quinientos seiscientos setecientos ochocientos "
        "novecientos",
        2,
    ).items()
}
NUMBER_WORDS = frozenset(_WORDS) | {"mil", "thousand", "hundred"}
_ORDINALS = _listed(
    "first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth "
    "thirteenth fourteenth fifteenth sixteenth seventeenth eighteenth nineteenth twentieth",
    1,
) | {"thirtieth": 30}
MONTHS = _listed(
    "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre", 1
) | _listed(
    "january february march april may june july august september october november december", 1
)
WEEKDAYS = _listed("lunes martes miercoles jueves viernes sabado domingo") | _listed(
    "monday tuesday wednesday thursday friday saturday sunday"
)
_MONTH = "|".join(MONTHS)
_WEEKDAY = "|".join(WEEKDAYS)

_PART_ES = r"(?:manana|tarde|noche|madrugada)"
_PART_EN = r"(?:morning|afternoon|evening|night)"
_NOT_COUNT = r"(?! ?(?:minut|hour|hora|day|dia|week|semana|opci|option|person|time|vece))"
_TIME = re.compile(
    r"\b(?P<h1>\d{1,2}):(?P<m1>\d\d)\b"
    r"|\b(?P<past>\d{1,2}|half|quarter)"
    r" (?P<way>past|after|till|(?<!\b[1-46-9] )(?<!\b1[12] )to) (?P<h2>\d{1,2})\b"
    r"|\blas? (?P<h3>\d{1,2})(?![:\d])"
    r"(?: (?P<sign>y|menos) (?P<m3>\d{1,2}|media|cuarto)\b| (?P<m3b>[1-5]\d)\b)?"
    r"|\b(?P<h12>1[0-2]|[1-9]) y (?P<m12>[1-5]\d)\b"
    + _NOT_COUNT
    + r"|\b(?P<h11>1[0-2]|[1-9]) (?P<sign2>y|menos) (?P<m11>media|cuarto)\b"
    r"|\b(?P<h4>1[0-2]|[1-9]) (?:0 )?(?P<m4>[0-5]?\d)\b"
    + _NOT_COUNT
    + r"|\b(?:at|by|around|until|before|after) (?P<h5>1[0-2]|[1-9])\b(?!:| (?:0 )?[0-5]?\d\b)"
    + _NOT_COUNT
    +
    # Rangos: “de 9 a 11”, “between 9 and 11”, “from 9 to 11”.
    r"|\b(?:de|entre|from|between) (?:las )?(?P<h6>1[0-2]|[1-9])"
    r"(?= (?:a|y|to|and) (?:las )?\d{1,2}\b)"
    r"|(?<=\d (?:a|y) )(?P<h7>1[0-2]|[1-9])\b"
    + _NOT_COUNT
    + r"|(?<=\d (?:to) )(?P<h8>1[0-2]|[1-9])\b"
    + _NOT_COUNT
    + r"|(?<=\d (?:and) )(?P<h9>1[0-2]|[1-9])\b"
    + _NOT_COUNT
    # “9 to 11” suelto es un rango; “5 to 9” y “10 to 9” son minutos para la hora.
    + r"|\b(?P<h13>[1-46-9]|1[12])(?= to (?:1[0-2]|[1-9])\b"
    + _NOT_COUNT
    + r")"
    r"|\b(?P<h10>1[0-2]|[1-9])(?= ?(?:o'?clock|[ap]\.? ?m\b|en punto|de la "
    + _PART_ES
    + r"|in the "
    + _PART_EN
    + r"|at night|tonight))"
)
_HALF = re.compile(
    r"^[ ,]*(?:(?P<am>a\.? ?m\b|(?:in the|this) morning|(?:de|por|en) la (?:manana|madrugada))"
    r"|(?P<pm>p\.? ?m\b|(?:in the|this) (?:afternoon|evening)|at night|tonight"
    r"|(?:de|por|en) la (?:tarde|noche)|esta (?:tarde|noche)))"
)
_DAY = re.compile(
    r"\b(?P<after>pasado manana|(?:the )?day after tomorrow)\b"
    r"|\b(?P<tomorrow>manana|tomorrow)\b"
    r"|\b(?P<today>hoy|today|tonight|esta noche|esta tarde)\b"
    rf"|\b(?P<weekday>{_WEEKDAY})\b"
    r"(?: (?:the )?(?P<n1>\d{1,2})(?:st|nd|rd|th)?\b(?! (?:o|y|in|de la|[ap]\.? ?m)\b))?"
    rf"|\b(?P<n2>\d{{1,2}}) de (?P<mo2>{_MONTH})\b"
    rf"|\b(?P<mo3>{_MONTH}) (?:the )?(?P<n3>\d{{1,2}})(?:st|nd|rd|th)?\b"
    r"|\bthe (?P<n4>\d{1,2})(?:st|nd|rd|th)\b"
)


_UNIT = re.compile(r"\b(\d{1,4})( ?)([a-z])\b(?!'|\.? ?m\b)")


# “at 9 Harbor Road” es una dirección, no las nueve. “At 9 on your street” sí es una hora.
_HOUSE = re.compile(
    r"\b(\d{1,5}) (?=(?:(?!(?:on|in|at|to|the|your|my|that|this|and|or|of|for|by|from|down|near|am"
    r"|pm|tonight|tomorrow|today|across|is|will)\b)[a-z']+ ){1,2}"
    r"(?:road|street|avenue|lane|drive|court|boulevard|square|plaza)\b)"
)


def plain(text: str) -> str:
    """Minúsculas y sin tildes."""
    text = unicodedata.normalize("NFKD", text.lower().replace("’", "'"))
    text = "".join(c for c in text if not unicodedata.combining(c))
    return unicodedata.normalize("NFC", text)  # vuelve a unir las sílabas coreanas


def in_digits(text: str) -> str:
    """`plain` con los números escritos en cifras: “diez y cuarto” queda “10 y cuarto”."""
    tokens = re.findall(r"\d+|[^\W\d_]+(?:'[^\W\d_]+)?|\s+|[^\w\s]|_", plain(text))
    out: list[str] = []
    i = 0
    while i < len(tokens):
        value, used = _number(tokens, i)
        if used:
            out.append(str(value))
            i += used
        else:
            out.append(tokens[i])
            i += 1
    joined = "".join(out)
    joined = re.sub(r"\ba la una\b", "a las 1", joined)
    joined = re.sub(
        # “the first” y “the second” casi nunca son una fecha: son opciones.
        rf"\b((?:{_WEEKDAY}),? the|{_MONTH}|{_WEEKDAY}|the(?! (?:first|second|third)\b)) "
        rf"({'|'.join(_ORDINALS)})\b",
        lambda m: f"{m[1]} {_ORDINALS[m[2]]}th",
        joined,
    )
    joined = re.sub(
        r"\b(20|30)[ -](first|second|third|fourth|fifth|sixth|seventh|eighth|ninth)\b",
        lambda m: f"{int(m[1]) + _ORDINALS[m[2]]}th",
        joined,
    )
    joined = re.sub(rf"\b({_MONTH}) (\d+)(?:st|nd|rd|th)\b", r"\1 \2", joined)
    # Leído cifra por cifra: “uno cero cuatro dos”.
    return re.sub(r"\b\d(?:[ ,-]+\d){2,}\b", lambda m: re.sub(r"\D", "", m[0]), joined)


def _number(tokens: list[str], i: int) -> tuple[int, int]:
    """Valor y cuántas piezas ocupa. Cero piezas si no empieza un número."""
    first = tokens[i]
    if first == "mil" and i + 2 < len(tokens) and tokens[i + 2] in _WORDS:
        rest, used = _number(tokens, i + 2)
        return 1000 + rest, 2 + used
    if first not in _WORDS:
        return 0, 0
    if first == "oh" and not (i >= 2 and (tokens[i - 2] in _WORDS or tokens[i - 2].isdigit())):
        return 0, 0
    if first in ("uno", "one") and not _beside_number(tokens, i):
        return 0, 0
    value, used = _WORDS[first], 1

    def after(offset: int) -> str:
        return tokens[i + offset] if i + offset < len(tokens) else ""

    if 20 <= value < 100 and value % 10 == 0:
        if after(used + 1) == "y" and 0 < _WORDS.get(after(used + 3), 0) < 10 and value >= 30:
            return value + _WORDS[after(used + 3)], used + 4
        if (
            first in _TENS["en"].split()
            and after(used) in (" ", "-")
            and 0 < _WORDS.get(after(used + 1), 0) < 10
        ):
            value, used = value + _WORDS[after(used + 1)], used + 2
    if after(used) == " " and after(used + 1) == "hundred":
        value, used = value * 100, used + 2
        offset = used + 3 if after(used + 1) == "and" else used + 1
        rest, more = _number(tokens, i + offset) if after(offset) else (0, 0)
        return (value + rest, offset + more) if more and rest < 100 else (value, used)
    if value >= 100 and after(used) == " " and 0 < _WORDS.get(after(used + 1), 0) < 100:
        rest, more = _number(tokens, i + used + 1)
        return value + rest, used + 1 + more
    if after(used) == " " and after(used + 1) in ("mil", "thousand"):
        value, used = value * 1000, used + 2
        if after(used + 1) in _WORDS:
            rest, more = _number(tokens, i + used + 1)
            return value + rest, used + 1 + more
    return value, used


def _beside_number(tokens: list[str], i: int) -> bool:
    near = [tokens[j] for j in (i - 2, i + 2) if 0 <= j < len(tokens)]
    # “one hundred thirty-two”: lo que sigue a “one” también es parte del número.
    big = i + 2 < len(tokens) and tokens[i + 2] in ("hundred", "thousand")
    return big or any(word.isdigit() or word in _WORDS for word in near)


@dataclass(frozen=True)
class Moment:
    """Una hora dicha: minutos desde las doce, y lo que se dijo del día."""

    minutes: int
    afternoon: bool | None
    day: str | None
    """`today`, `tomorrow`, `after`, `wd:1`, `d:5`, `d:5/1`."""
    at: int = field(default=0, compare=False)
    """Dónde aparece, en el texto con cifras."""


@dataclass
class Mentions:
    moments: list[Moment] = field(default_factory=list)
    days: list[str] = field(default_factory=list)
    days_at: list[int] = field(default_factory=list)
    numbers: list[str] = field(default_factory=list)
    units: list[str] = field(default_factory=list)
    """Cifra pegada a una letra: `4b`."""


def mentions(text: str) -> Mentions:
    flat = in_digits(text)
    found = Mentions()
    days: list[tuple[int, str]] = []

    # Primero los códigos, para que “4 B” no se lea como una hora.
    def unit(match: re.Match[str]) -> str:
        if match[2] and match[3] in "aeoy":  # “de 9 a 11”, “4 o 5”
            return match[0]
        found.units.append(match[1] + match[3])
        return " " * len(match[0])

    flat = _UNIT.sub(unit, flat)
    houses = _HOUSE.findall(flat)
    flat = _HOUSE.sub(lambda match: " " * len(match[0]), flat)

    def day(match: re.Match[str]) -> str:
        if match["after"]:
            days.append((match.start(), "after"))
        elif match["tomorrow"]:
            # “mañana” también es la parte del día: “de la mañana”.
            if re.search(r"\b(?:la|esta) $", flat[: match.start()]):
                return match[0]
            days.append((match.start(), "tomorrow"))
        elif match["today"]:
            days.append((match.start(), "today"))
            return match[0]
        elif match["weekday"]:
            days.append((match.start(), f"wd:{WEEKDAYS[match['weekday']]}"))
            if match["n1"]:
                days.append((match.start(), f"d:{match['n1']}"))
        elif match["mo2"]:
            days.append((match.start(), f"d:{match['n2']}/{MONTHS[match['mo2']]}"))
        elif match["mo3"]:
            days.append((match.start(), f"d:{match['n3']}/{MONTHS[match['mo3']]}"))
        elif match["n4"]:
            days.append((match.start(), f"d:{match['n4']}"))
        return " " * len(match[0])

    rest = _DAY.sub(day, flat)
    found.days = [name for _, name in days]
    found.days_at = [at for at, _ in days]

    def moment(match: re.Match[str]) -> str:
        minutes = _minutes(match)
        if minutes is None:
            return match[0]
        half = _HALF.match(rest[match.end() :])
        before = [name for at, name in days if at < match.start()]
        after = [name for at, name in days if at >= match.start()]
        found.moments.append(
            Moment(
                minutes % 720,
                None if half is None else half["pm"] is not None,
                before[-1] if before else after[0] if after else None,
                match.start(),
            )
        )
        return " " * len(match[0])

    rest = _TIME.sub(moment, rest)
    found.numbers = houses + re.findall(r"\d+", rest)
    return found


def _minutes(match: re.Match[str]) -> int | None:
    named = {"half": 30, "media": 30, "quarter": 15, "cuarto": 15}

    def value(name: str) -> int:
        text = match[name]
        return named.get(text) or int(text)

    if match["h1"]:
        hour, minute = int(match["h1"]), int(match["m1"])
    elif match["h2"]:
        hour, minute = int(match["h2"]), value("past")
        minute = -minute if match["way"] in ("to", "till") else minute
    elif match["h3"]:
        hour, minute = int(match["h3"]), 0
        if match["m3"]:
            minute = -value("m3") if match["sign"] == "menos" else value("m3")
        elif match["m3b"]:
            minute = int(match["m3b"])
    elif match["h12"]:
        hour, minute = int(match["h12"]), int(match["m12"])
    elif match["h11"]:
        minute = -value("m11") if match["sign2"] == "menos" else value("m11")
        hour = int(match["h11"])
    elif match["h4"]:
        hour, minute = int(match["h4"]), int(match["m4"])
    else:
        plain_hours = ("h5", "h6", "h7", "h8", "h9", "h10", "h13")
        hour, minute = int(next(match[name] for name in plain_hours if match[name])), 0
    return hour * 60 + minute if hour <= 24 and minute < 60 else None


@dataclass
class Facts:
    """Lo que el servidor sabe de verdad en este turno."""

    now: datetime
    moments: list[datetime] = field(default_factory=list)
    clock: set[int] = field(default_factory=set)
    """Horas sin fecha, en minutos desde las doce."""
    numbers: set[str] = field(default_factory=set)
    units: set[str] = field(default_factory=set)
    days: set[str] = field(default_factory=set)

    def learn(self, value: Any) -> None:
        if isinstance(value, dict):
            self.learn(list(value.values()))
        elif isinstance(value, Iterable) and not isinstance(value, str):
            for item in value:
                self.learn(item)
        elif isinstance(value, str) and "T" in value and (moment := _moment(value)):
            self.moments.append(moment.astimezone(self.now.tzinfo))
        elif value is not None and not isinstance(value, bool):
            found = mentions(str(value))
            self.clock |= {item.minutes for item in found.moments}
            self.numbers |= {number.lstrip("0") or "0" for number in found.numbers}
            self.units |= set(found.units)
            self.days |= set(found.days)

    def knows_time(self, said: Moment) -> bool:
        if said.minutes in self.clock:
            return True
        return any(
            (at.hour * 60 + at.minute) % 720 == said.minutes
            and said.afternoon in (None, at.hour >= 12)
            and (said.day is None or self._is_day(said.day, at))
            for at in self.moments
        )

    def is_now(self, said: Moment) -> bool:
        """La hora actual, con unos minutos de margen."""
        apart = abs((self.now.hour * 60 + self.now.minute) % 720 - said.minutes)
        return min(apart, 720 - apart) <= 5

    def minutes_left(self, minutes: int) -> bool:
        """Lo que falta para una hora comprobada, redondeado a cinco minutos."""
        left = ((at - self.now).total_seconds() / 60 for at in self.moments)
        return minutes >= 10 and any(abs(minutes - real) <= 3 for real in left)

    def knows_day(self, day: str) -> bool:
        if day in ("today", "tomorrow", "after"):
            return True  # Solas no afirman nada; con una hora, las revisa `knows_time`.
        return any(self._is_day(day, at) for at in [self.now, *self.moments])

    def _is_day(self, day: str, at: datetime) -> bool:
        kind, _, value = day.partition(":")
        if kind == "wd":
            return at.weekday() == int(value)
        if kind == "d":
            number, _, month = value.partition("/")
            return at.day == int(number) and (not month or at.month == int(month))
        ahead = {"today": 0, "tomorrow": 1, "after": 2}[kind]
        return (at.date() - self.now.date()).days == ahead


def _moment(value: str) -> datetime | None:
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    return moment if moment.tzinfo else None
