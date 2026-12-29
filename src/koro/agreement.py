"""Cuándo la persona aceptó el resumen. Lo decide el servidor, no el modelo. RF-11."""

import re
import unicodedata

from koro.contracts import CaseFile, Pack, Utterance
from koro.packs import case_fields, missing_fields

ORDERS = ("crear_orden", "crear_reporte")
"""Lo que sale con los datos del expediente: después, el expediente ya no cambia."""
WRITES = (*ORDERS, "reservar_visita")
"""Lo que la puerta solo deja pasar con los datos confirmados."""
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
    r"|cambi[aoe]|mais (?:pas|non)|aber nicht|но не|ale nie|men ikke)\b"
    r"|不是|不对|違い|ではなく|아니",
    re.I,
)


# Los ocho idiomas que siguen los escribió un modelo: specs/pending.md, N-3.
_NO = re.compile(
    r"^\W*(?:no|nope|nah|non|nein|nie|nei|нет|не)\b|^\W*(?:いいえ|いえ|違|아니|아뇨|不|没有)", re.I
)
_INSTEAD = re.compile(
    r"\b(?:mejor (?:no|otr[oa]|el|la|a|al|en|ll[eé]v\w+)|en realidad|actually|instead"
    r"|plutôt|en fait|lieber|eigentlich|doch|raczej|właściwie|jednak|heller|egentlig"
    r"|лучше|вообще-то|на самом деле)\b|やっぱり|実は|それより|그냥|사실|차라리|还是|其实|改成",
    re.I,
)
_DENIES = re.compile(
    r"\b(?:no|not|ni|ne|pas|nicht|kein\w*|nie|ikke|не|нет|ни)\b|n't\b|n'|ない|ません|안 |않|没|不",
    re.I,
)
_FILLER = {
    *("lleve", "lleva", "llevo", "mejor", "reali", "favor", "graci", "perdo", "quier", "tambi"),
    *("take", "taken", "pleas", "thank", "sorry", "actua", "inste", "would", "like", "just"),
    *("that", "this", "want", "bring"),
}
"""Lo que acompaña a un cambio sin ser el dato."""
_MAY_REPEAT = re.compile(
    r"\bPIN\b|algo más|anything else|\buna persona\b|\ba person\b"
    r"|autre chose|noch etwas|sonst noch|coś jeszcze|noe (?:mer|annet)|ещ[её] что"
    r"|что-(?:то|нибудь) ещ|他に|ほかに|더 (?:필요|도와)|다른|还有|别的"
    r"|une personne|(?:einem|einer|einen) (?:Person|Mensch)|с человеком"
    r"|z człowiekiem|et menneske|担当者|상담원|人工",
    re.I,
)
"""Preguntas que se pueden hacer varias veces: no piden un dato del caso."""


_STOPS = str.maketrans("。！？", ".!?")
_NOT_READ = re.compile(
    r"^\W*(?:true|false|sí|si|no|yes|oui|non|ja|nein|tak|nie|nei|да|нет|はい|いいえ|네|예|아니요|是|不是|没有)\W*$"
    r"|\bno (?:lo )?(?:sabe|sé)\b|\bnot sure\b|\bunknown\b|n't know\b|\b(?:sait|sais) pas\b"
    r"|\bunbekannt\b|\bweiß\b.*\bnicht\b|\bnicht bekannt\b|\bnie wie(?:m|domo)?\b|\bvet ikke\b"
    r"|\bukjent\b|\bне зна\w+|неизвестно|[分わ]か?ら(?:ない|ず)|不明|모르|모름|不知道|不清楚",
    re.I,
)
"""Un sí, un no o un “no sabe” no es un texto que la persona tenga que oír tal cual."""


def as_marks(text: str) -> str:
    """Signos iguales en todos los idiomas. El japonés y el chino preguntan también con か y 吗."""
    return re.sub(r"([か吗])\.", r"\1?", text.translate(_STOPS))


def unconfirmed(pack: Pack, case: CaseFile) -> list[str]:
    """Datos obligatorios que la persona dio pero aún no confirmó."""
    return [
        item.name
        for item in case_fields(pack, case)
        if item.required
        and item.name != pack.manifest.identity_field
        and item.name in case.fields
        and not case.fields[item.name].confirmed
    ]


def corrects(case: CaseFile, recent: list[Utterance]) -> bool:
    """Lo último que dijo la persona niega o cambia algo de lo anotado."""
    said = _last_said(recent)
    return bool(_NO.match(said)) or _changes(case, said)


def changes(case: CaseFile, recent: list[Utterance]) -> bool:
    """Como `corrects`, sin contar un “no” suelto: “no, eso es todo”."""
    return _changes(case, _last_said(recent))


def _last_said(recent: list[Utterance]) -> str:
    said = recent[-1].text if recent and recent[-1].speaker == "caller" else ""
    return said.replace("’", "'")


def _changes(case: CaseFile, answer: str) -> bool:
    """“Mejor al taller Miller” no cambia nada si el taller Miller ya está anotado."""
    if _CORRECTS.search(answer):
        return True
    found = _INSTEAD.search(answer)
    if not found:
        return False
    if _DENIES.search(answer[found.start() :]):
        return True
    new = _stems(answer[found.end() :]) - _FILLER
    noted = [_stems(item.value) for item in case.fields.values() if isinstance(item.value, str)]
    return not new or not any(new <= words for words in noted)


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
    read = " ".join(item.text for item in before[start:])
    # Quien contesta antes de que acabe la pregunta la corta, pero también la contesta.
    asked = "?" in as_marks(read) or any(item.interrupted for item in before[start:])
    if not asked or not says_yes(answer) or _changes(case, answer):
        return False
    heard = _stems(read)
    texts = [
        value
        for name in unconfirmed(pack, case)
        # El horario es un id: KORO lo lee como fecha y hora.
        if name != "visit_slot"
        and isinstance(value := case.fields[name].value, str)
        and not _NOT_READ.search(value)
    ]
    return all(not _stems(text) or _stems(text) & heard for text in texts)


def says_yes(answer: str) -> bool:
    """El sí puede venir después de una queja: “¿Otra vez? Sí, ya te dije”."""
    if _YES.match(answer):
        return not re.fullmatch(r"\W*\w+\W*\?\W*", answer)
    answer = answer.translate(_STOPS)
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
    found = re.findall(r"[^.!?¿]+(?=\?)", as_marks(text))
    return _stems(found[-1]) if found and not _MAY_REPEAT.search(found[-1]) else set()


def _same_question(one: set[str], other: set[str]) -> bool:
    return len(one & other) >= max(2, 0.6 * min(len(one), len(other)))


def ready(pack: Pack, case: CaseFile, recent: list[Utterance]) -> bool:
    """Falso si la puerta va a negar la orden o la visita: falta un dato o falta el sí."""
    if set(missing_fields(pack, case)) - {pack.manifest.identity_field}:
        return False
    return not unconfirmed(pack, case) or agreed(pack, case, recent)


def _stems(text: str) -> set[str]:
    """Comienzos de las palabras largas: “gotea” y “goteando” cuentan como la misma."""
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    # Sin esto, cada sílaba coreana queda partida en sus letras.
    text = unicodedata.normalize("NFC", text)
    stems = {
        word[:5] for word in re.findall(r"[^\W\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7a3]{4,}", text)
    }
    # El japonés y el chino no separan palabras, y el coreano les pega terminaciones: por pares.
    for run in re.findall(r"[\u30a0-\u30ff\u4e00-\u9fff]{2,}|[\uac00-\ud7a3]{2,}", text):
        stems |= {run[i : i + 2] for i in range(len(run) - 1)}
    return stems
