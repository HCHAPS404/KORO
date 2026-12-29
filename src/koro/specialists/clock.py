"""Fechas en palabras: el modelo las lee y no tiene que calcularlas."""

from datetime import datetime
from typing import Any

from koro.contracts.common import Language

_DAYS = {
    "es": ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"],
    "en": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
}
_MONTHS_ES = "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre"
_MONTHS_EN = "January February March April May June July August September October November"
_MONTHS = {
    "es": [*_MONTHS_ES.split(), "diciembre"],
    "en": [*_MONTHS_EN.split(), "December"],
}
_NEAR = {
    "es": {-1: "ayer", 0: "hoy", 1: "mañana", 2: "pasado mañana"},
    "en": {-1: "yesterday", 0: "today", 1: "tomorrow"},
}


def in_words(value: Any, now: datetime, language: Language) -> Any:
    """Cambia cada fecha ISO de un resultado por “hoy lunes 4 de enero, 10:15 PM”."""
    if isinstance(value, dict):
        return {name: in_words(item, now, language) for name, item in value.items()}
    if isinstance(value, list):
        return [in_words(item, now, language) for item in value]
    if not isinstance(value, str) or "T" not in value:
        return value
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return value
    if moment.tzinfo is None:
        return value
    return moment_in_words(moment.astimezone(now.tzinfo), now, language)


def moment_in_words(moment: datetime, now: datetime, language: Language) -> str:
    spoken = "es" if language == "es" else "en"
    day, month = (
        _DAYS[spoken][moment.weekday()],
        _MONTHS[spoken][moment.month - 1],
    )
    date = f"{day} {moment.day} de {month}" if spoken == "es" else f"{day}, {month} {moment.day}"
    days = (moment.date() - now.date()).days
    near = _NEAR[spoken].get(days)
    if days > 6:  # Sin esto, el modelo dice “este jueves” de uno que cae la otra semana.
        date += f" (en {days} días)" if spoken == "es" else f" (in {days} days)"
    return f"{f'{near} ' if near else ''}{date}, {moment.strftime('%I:%M %p').lstrip('0')}"
