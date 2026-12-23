"""Cuándo la persona aceptó el resumen. Lo decide el servidor, no el modelo. RF-11."""

import re
import unicodedata

from koro.contracts import CaseFile, Pack, Utterance
from koro.packs import case_fields, missing_fields

WRITES = ("crear_orden", "reservar_visita")
"""Lo que la puerta solo deja pasar con los datos confirmados."""
_FROM_SERVER = {"unit", "visit_slot"}
"""La unidad la da el PIN. El horario es un id: KORO lo lee como fecha y hora."""
_YES = re.compile(
    r"^\W*(?:(?:u+h*m*|m+h*m+|bueno|pues|ah|oh|ay|well|hey|que|ya)\b\W*)*"
    # Sin tilde, solo vale el “si” que va aparte: “si quieren” pone una condición.
    r"(?:sí\b|si(?=\W*$|[,.;:!])|yes\b|yeah\b|yep\b|yup\b|sure\b|ok\b|okay\b|vale\b|claro\b|dale\b"
    r"|correct[oa]?\b|exact(?:o|amente|ly)?\b|confirm(?:o|ado|ed)\b|de acuerdo\b|así es\b|eso es\b"
    r"|eso mismo\b|está bien\b|perfect[oa]?\b|that's (?:right|correct|fine)\b|right\b|go ahead\b"
    r"|please do\b|(?:te |le |se |les )?lo (?:he )?(?:confirm|dije|dicho)|I (?:already )?confirm"
    # Sin revisar por hablantes nativos: specs/pending.md, N-1.
    r"|oui\b|d'accord\b|c'est (?:ça|bon|exact)|ja\b|jawohl\b|genau\b|richtig\b|stimmt\b|riktig\b"
    r"|stemmer\b|tak\b|zgadza się|dokładnie\b|да\b|верно\b|правильно\b|конечно\b"
    r"|はい|ええ|そうです|お願いします|네|예|맞아요|맞습니다|是的?|对|好的?|可以|没错)",
    re.I,
)
_CORRECTS = re.compile(
    r"\b(?:pero no|but no|no es (?:eso|así|esa)|that's not|not quite|espera|espere|wait|hold on"
    r"|mejor (?:no|otr[oa]|el|la)|cambi[aoe]|mais (?:pas|non)|aber nicht|но не|ale nie|men ikke)\b"
    r"|不是|不对|違い|ではなく|아니",
    re.I,
)


_NO = re.compile(r"^\W*(?:no|nope|nah)\b", re.I)
_MAY_REPEAT = re.compile(r"\bPIN\b|algo más|anything else|\buna persona\b|\ba person\b", re.I)
"""Preguntas que se pueden hacer varias veces: no piden un dato del caso."""


def unconfirmed(pack: Pack, case: CaseFile) -> list[str]:
    """Datos obligatorios que la persona dio pero aún no confirmó."""
    return [
        item.name
        for item in case_fields(pack, case)
        if item.required
        and item.name != "unit"
        and item.name in case.fields
        and not case.fields[item.name].confirmed
    ]


def agreed(pack: Pack, case: CaseFile, recent: list[Utterance]) -> bool:
    """KORO leyó los datos en una pregunta y la persona contestó que sí.

    Cada texto por confirmar tiene que sonar en lo que KORO leyó. Los datos de sí o no quedan
    cubiertos por ese mismo sí: la persona ya los había contestado uno por uno.
    """
    if len(recent) < 2 or recent[-1].speaker != "caller":
        return False
    answer = recent[-1].text.replace("’", "'")
    # KORO puede hablar dos veces seguidas: antes y después de una herramienta.
    before = recent[:-1]
    start = next((i for i in range(len(before), 0, -1) if before[i - 1].speaker != "koro"), 0)
    read = " ".join(item.text for item in before[start:]).replace("？", "?")
    # Quien contesta antes de que acabe la pregunta la corta, pero también la contesta.
    asked = "?" in read or any(item.interrupted for item in before[start:])
    if not asked or not says_yes(answer) or _CORRECTS.search(answer):
        return False
    heard = _stems(read)
    texts = [
        value
        for name in unconfirmed(pack, case)
        if name not in _FROM_SERVER and isinstance(value := case.fields[name].value, str)
    ]
    return all(not _stems(text) or _stems(text) & heard for text in texts)


def says_yes(answer: str) -> bool:
    """El sí puede venir después de una queja: “¿Otra vez? Sí, ya te dije”."""
    if _YES.match(answer):
        return not re.fullmatch(r"\W*\w+\W*\?\W*", answer)
    parts = re.findall(r"[^.!?]+[.!?]*", answer)
    return any(_YES.match(part) and not part.endswith("?") for part in parts) and not any(
        _NO.match(part) for part in parts
    )


def times_asked(recent: list[Utterance]) -> int:
    """Cuántas veces seguidas KORO hizo la misma pregunta y la persona ya le contestó.

    Compara palabras, no significado: dos preguntas distintas sobre lo mismo cuentan aparte.
    """
    if not recent or recent[-1].speaker != "caller":
        return 0
    asked: list[set[str]] = []
    heard: list[str] = []
    for item in [*recent, Utterance(speaker="caller", text="", language=recent[-1].language)]:
        if item.speaker == "koro":
            heard.append(item.text + ("?" if item.interrupted else ""))
        elif heard:
            asked.append(_question(" ".join(heard)))
            heard = []
    count = 0
    for question in reversed(asked):
        if not _same_question(question, asked[-1]):
            break
        count += 1
    return count


def _question(text: str) -> set[str]:
    """Las palabras de la última pregunta, si pide un dato."""
    found = re.findall(r"[^.!?¿]+(?=\?)", text.replace("？", "?"))
    return _stems(found[-1]) if found and not _MAY_REPEAT.search(found[-1]) else set()


def _same_question(one: set[str], other: set[str]) -> bool:
    return len(one & other) >= max(2, 0.6 * min(len(one), len(other)))


def ready(pack: Pack, case: CaseFile, recent: list[Utterance]) -> bool:
    """Falso si la puerta va a negar la orden o la visita: falta un dato o falta el sí."""
    if set(missing_fields(pack, case)) - {"unit"}:
        return False
    return not unconfirmed(pack, case) or agreed(pack, case, recent)


def _stems(text: str) -> set[str]:
    """Comienzos de las palabras largas: “gotea” y “goteando” cuentan como la misma."""
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return {word[:5] for word in re.findall(r"\w{4,}", text)}
