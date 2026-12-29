"""Revisa lo que el modelo quiere decir contra lo que el servidor sabe. RF-08 y RNF-12."""

import json
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from difflib import get_close_matches
from pathlib import Path

from pydantic import ValidationError

from koro.agreement import WRITES, ready
from koro.contracts import FieldUpdate, Pack, TurnInput, TurnOutput
from koro.contracts.common import Language
from koro.contracts.turn import NamedValue
from koro.packs import next_specialist, safety_triggers
from koro.specialists import Header
from koro.specialists.prompt import (
    actions_left,
    needs_person,
    pin_pending,
    spent_tools,
    unnotifiable,
)
from koro.tools.catalog import CATALOG, fits

from .claims import EFFECTS, Evidence, denies, forbidden, unproven
from .facts import MONTHS, WEEKDAYS, Facts, in_digits, mentions, plain

READS: frozenset[Language] = frozenset({"es", "en"})
"""Idiomas en que la guardia entiende números en palabras y afirmaciones."""
MIN_CONFIDENCE = 0.4
_WORKERS = ("dispatch", "agenda", "registry")
MAX_SENTENCE = 45
MAX_TURN = 75
"""En palabras. Un turno normal tiene unas 25."""

_TIMED = re.compile(
    r"\b(\d+)(?: (?:o|a|or|to) \d+)? ?"
    r"(?:min|hour|hora(?!ri)|segundo|second|dia|day|semana|week|dolar|dollar|usd|peso|euro|buck|percent|%)"
)
_TECHNICIAN = re.compile(
    r"^\W*([A-ZÁÉÍÓÚÑ]\w+)(,)?(?(2)| (?:is|es|will be|será))"
    r" (?:the|your|el|la|tu|su|our|nuestro) (?:técnic|plomer|cerrajer|technician|plumber|locksmith)"
    r"\w*(?(2),)"
)
"""Al comienzo de la frase, un nombre no se distingue de una palabra: “Ramiro, el plomero…”."""
_COUNTED = re.compile(
    r"^ (?:\w+ )?(?:tecnic|technician|reporte|report|queja|complaint|persona|people|orden|order"
    r"|visita|visit|unidad|unit|vecin|neighbo|llamad|call)"
)
"""Contar esto es un dato, aunque el número sea pequeño: “ya hay tres reportes”."""
_MONEY = re.compile(r"[$€£] ?(\d+)|\b(\d+) ?(?:dolar|dollar|usd|peso|euro|buck)")
_RECALLS = re.compile(
    r"\b(?:desde|empezo|comenzo|dices|dijiste|cuentas|mencionaste|entiendo que|llevas?|hace|"
    r"since|started|began|you said|you mentioned|you told|i understand|ago|been)\b"
)
_CLOCK = re.compile(r"\b(?:son las|es la|ahora|ahorita|it's|it is|now|at|as of)\b")
_ADDRESS = re.compile(
    r"\b(?:[Cc]alle|[Aa]venida|[Aa]v\.|[Cc]arrera|[Bb]ulevar|[Pp]laza)\s+(?:[A-ZÁÉÍÓÚÑ]\w+|\d+)"
    r"|\b(?:\d+\s+)?(?:[A-Z]\w+\s+)+(?:Street|St|Avenue|Ave|Road|Rd|Drive|Boulevard|Blvd|Lane)\b"
)
_DONE = re.compile(r"^\W*(?:listo|done|all done|all set)\b\s*[,.!;:]+\s*", re.I)
_TITLE = re.compile(
    r",? (?:señora?|señorita|caballero|joven|mij[ao]|mijit[ao]|ma'am|madam|sir|miss|dear|honey)"
    r"(?=[,.!?…]|$)"
    r"|^(?:señora?|señorita|caballero|ma'am|madam|sir), ",
    re.I,
)
"""KORO no sabe el género ni la edad de quien llama."""
_PERSON_WHO = re.compile(
    r"\b((?:pas|comunic|conect|transfier)\w* (?:ahora |ya )?con (?:una persona|alguien)"
    r"(?: ahora| ya)?(?: mismo)?"
    r"|(?:pass|connect|transfer|hand)\w* you (?:over |now )?(?:to|with) (?:a person|someone)"
    r"(?: (?:right )?now)?)"
    r" (?:que|para|who|to|that|so)\b[^.,;?!]*",
    re.I,
)
"""Lo que esa persona podrá hacer o decir no lo sabe KORO: basta con anunciar el traspaso."""
_NEXT_PERSON = re.compile(
    r"\b(?:person|someone|operator|agent|representative|colleague)\b[^.?!]{0,20}"
    r"\b(?:who|that) (?:can|will|could)\b[^.?!]*"
    r"\b(?:tell|answer|give|confirm|check|restore|say|when)\b",
    re.I,
)
"""Lo mismo en una traducción, donde no se puede recortar el original."""
_OTHER_MONEY = re.compile(
    r"\b(?:euros?|zloty(?:s|ch)?|rubles?|yuan|yen|kroner|crowns|\d+ won)\b", re.I
)
_THANKS = r"(?:gracias|thanks|thank you|perfecto|perfect|claro|sure|entiendo|got it|okay|sí|yes)"
_DOLLARS = re.compile(r"(?<![\d.,])(\d+) ?(?:dolar(?:es)?|dollars?)\b(?!,? (?:and|con|y) \d)")
_LINK = re.compile(r"https?://|www\.|\b[\w-]+\.(?:com|org|net|io)\b|\S+@\S+", re.I)
_MARKUP = re.compile(r"^\s*(?:[-*•]|#+|\d+[.)])\s+|[*#`~<>|{}\[\]•]")
_NAME = re.compile(r"(?<![.!?…:“\"¿¡]\s)(?<!^)(?<![¿¡“\"])\b([A-ZÁÉÍÓÚÑ][a-záéíóúüñ]+)\b")


_ROADS = frozenset(("calle", "avenida", "street", "avenue", "ave", "road", "drive", "lane"))


def _words(text: str) -> frozenset[str]:
    return frozenset(text.split())


_ALWAYS_NAMES = _words(
    "scheduling dispatch reception registry maintenance koro i i'm i'll i've ok "
    "okay pin sms english spanish ingles espanol twilio"
)
_COMMON: dict[Language, frozenset[str]] = {
    "es": _words(
        "el la los las que de en un una por para con te tu su lo es esta estoy voy no se del al "
        "ya hay si mi me le como cuando gracias perfecto entiendo claro entonces soy eso ahora "
        "mucho nada vamos bien tambien aqui esto"
    ),
    "en": _words(
        "the a an is are you your i to of and in for it that this with on we will can do my be "
        "have what when thanks thank got sure sorry perfect right now"
    ),
    "fr": _words(
        "le les des est vous je et une dans pour avec sur votre pas ce de la en que me merci nous "
        "ne qui par plus un il au du si mais bien cela ca tout suis"
    ),
    "de": _words(
        "der die das und ist sie ich ein eine nicht mit auf fur wir ihr zu es den von im bei danke "
        "sind haben dem in noch hier an"
    ),
    "pl": _words(
        "jest nie na do sie czy pan pani prosze ze jak dla mam to w z i o a u od po za juz tak "
        "dziekuje dolarow dolary rozumiem"
    ),
    "no": _words(
        "det er jeg du og ikke pa til som har vi kan med av en i for at der den deg meg takk a et "
        "om na sa fra"
    ),
}
_SCRIPTS: dict[Language, tuple[str, ...]] = {
    "ru": ("CYRILLIC",),
    "ja": ("HIRAGANA", "KATAKANA", "CJK"),
    "ko": ("HANGUL",),
    "zh": ("CJK",),
}


@dataclass(frozen=True)
class Verdict:
    text: str
    """Limpio de símbolos. Es lo que puede sonar si no hay motivos."""
    reasons: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return not self.reasons


class Guard:
    """Una por paquete. No llama a nadie: revisar una frase toma menos de un milisegundo."""

    def __init__(self, pack: Pack, folder: Path) -> None:
        self._pack = pack
        known = _ALWAYS_NAMES | MONTHS.keys() | WEEKDAYS.keys()
        known |= {plain(item.display_name) for item in pack.manifest.specialists}
        for path in folder.glob("manuals/*.md"):
            manual = path.read_text(encoding="utf-8")
            # El título y las frases modelo del manual nombran áreas, como “Despacho”.
            known |= set(re.findall(r"\w+", plain(manual.partition("\n")[0])))
            for phrase in re.findall(r"“([^”]+)”", manual):
                known |= {plain(name) for name in _NAME.findall(phrase)}
        self._names = known
        self.staff = tuple(item.display_name for item in pack.manifest.specialists)
        self.unread = sorted(set(pack.manifest.languages) - READS)
        """Idiomas del paquete que solo se pueden revisar traducidos."""
        spoken = [say for trigger in pack.safety for say in trigger.say.values()]
        self._numbers = {number for say in spoken for number in mentions(say).numbers}

    def danger(self, turn: TurnInput) -> list[str]:
        """Disparadores en lo último que dijo la persona: no hace falta preguntarle al modelo."""
        last = turn.recent_turns[-1] if turn.recent_turns else None
        if last is None or last.speaker != "caller" or turn.specialist == "safety":
            return []
        return safety_triggers(self._pack, turn.case.language, last.text)

    def review(
        self, turn: TurnInput, header: Header, now: datetime, both: TurnInput | None = None
    ) -> "Review":
        """`both`: el mismo turno con lo dicho también en inglés. Ver `gloss.py`."""
        return Review(self._pack, turn, header, now, self._names, self._numbers, both)


class Review:
    """Un turno. Los datos conocidos se reúnen una sola vez."""

    def __init__(
        self,
        pack: Pack,
        turn: TurnInput,
        header: Header,
        now: datetime,
        names: frozenset[str],
        numbers: set[str],
        both: TurnInput | None = None,
    ) -> None:
        self._pack = pack
        self._turn = turn
        self._header = header
        action = header.action
        # Qué se pide y qué falta se mira en lo que se dijo; lo que se afirma, en los dos idiomas.
        turn = both or turn
        self._both = turn
        self._evidence = Evidence(turn, action.tool if action else None, header.handoff_request)

        self._proven = Facts(now, numbers=set(numbers))
        data = [item.result.data for item in turn.tool_results if item.result.status != "denied"]
        self._proven.learn(data)
        self._money = Facts(now)
        self._money.learn(data)
        self._proven.learn([field.value for field in turn.case.fields.values()])

        # Lo que dijo quien llama se puede repetir como suyo, no prometer como cierto.
        caller = [item.text for item in turn.recent_turns if item.speaker == "caller"]
        self._told = Facts(now)
        self._told.learn([*caller, turn.summary])
        if turn.specialist == "technician_outbound":
            # Aquí la hora la pone quien contesta.
            self._proven.learn([item.text for item in turn.recent_turns])

        self._written = plain(
            json.dumps([data, *(f.value for f in turn.case.fields.values())], ensure_ascii=False)
        )
        # La dirección que acaba de dar se le puede repetir; una anterior pudo corregirla.
        self._just_said = plain(" " + (caller[-1] if caller else ""))
        heard = plain(" ".join([*(item.text for item in turn.recent_turns), turn.summary]))
        self._names = names | set(re.findall(r"\w+", self._written + " " + heard))
        said = [f.value for f in turn.case.fields.values() if isinstance(f.value, str)] + caller
        self.places = tuple(dict.fromkeys(m[0] for text in said for m in _ADDRESS.finditer(text)))
        """Direcciones de esta llamada, para que la traducción interna las escriba igual."""
        self._cents = dict(re.findall(r"\b(\d+)\.(\d\d)\b", json.dumps(data, default=str)))
        self._codes = re.findall(r"\b([a-z])-(\d\d)(\d\d)\b", self._written)
        self._words = 0

    def header(self) -> tuple[str, ...]:
        """Lo que se sabe antes de la primera frase."""
        reasons = []
        action = self._header.action
        if self._header.confidence < MIN_CONFIDENCE:
            reasons.append("low_confidence")
        if self._turn.specialist == "reception" and self._header.handoff_request in _WORKERS:
            follows = next_specialist(self._pack, self._turn.case, "reception")
            if pin_pending(self._pack, self._turn):
                reasons.append("handoff_before_pin")
            elif follows and follows.role != self._header.handoff_request:
                reasons.append("handoff_wrong_role")
        if needs_person(self._pack, self._turn) and self._header.handoff_request not in (
            "human",
            "safety",
        ):
            reasons.append("needs_person")
        if action:
            spec = CATALOG[action.tool]
            if action.tool in spent_tools(self._turn):
                reasons.append("action_repeated")
            if not fits(self._pack, self._turn.case, action.tool):
                reasons.append("not_for_this_case")
            left = actions_left(self._pack, self._turn)
            if action.tool in left[1:]:
                reasons.append("wrong_order")
            elif action.tool == "enviar_sms" and unnotifiable(self._turn):
                reasons.append("nothing_to_notify")
            known = (self._pack, self._turn.case, self._turn.recent_turns)
            if action.tool in WRITES and left and not ready(*known):
                reasons.append("unconfirmed")
            try:
                spec.args.model_validate({item.name: item.value for item in action.args})
            except ValidationError:
                reasons.append("bad_args")
            if action.tool == "consultar_reporte" and not self._said_number(action.args):
                reasons.append("number_not_said")
        return tuple(reasons)

    def _said_number(self, args: list[NamedValue]) -> bool:
        """Si las cifras las dijo quien llama. “Thirty fifty” y “tres, cero, cinco, cero” valen."""
        case = self._turn.case.fields.get("report_number")
        heard = [str(case.value)] if case else []
        heard += [item.text for item in self._both.recent_turns if item.speaker == "caller"]
        said = [re.sub(r"\D", "", in_digits(re.sub(r"\boh?\b", "0", t, flags=re.I))) for t in heard]
        asked = "".join(re.sub(r"\D", "", str(item.value)) for item in args)
        return bool(asked) and any(asked in text for text in said)

    def sentence(self, text: str, english: str | None = None) -> Verdict:
        """`english` es la traducción de lo que va a sonar, en los idiomas que no están en `READS`.

        Se revisa la traducción y suena el original. Sin ella, la frase no se puede comprobar.
        """
        said = text
        language = self._turn.case.language
        if language not in READS:
            if english is None:
                return Verdict(_clean(said), ("unread",))
            text = _DONE.sub("", english)
        if not self._evidence.ok(*EFFECTS):
            # “Listo” sin nada comprobado confunde, aunque sea muletilla: se quita y ya.
            text = _DONE.sub("", text)
            text = text[:1].upper() + text[1:]
        text = _TITLE.sub("", text.replace("’", "'"))
        # Un especialista le habla a quien llama, no a otro especialista: “Gracias, Inés.”
        staff = "|".join(re.escape(i.display_name) for i in self._pack.manifest.specialists)
        text = re.sub(rf"\b({_THANKS}),? (?:{staff})(?=[.,!]|$)", r"\1", text, flags=re.I)
        text = _PERSON_WHO.sub(r"\1", text)
        text = text[:1].upper() + text[1:]
        flat = in_digits(text)
        never = forbidden(flat)
        others = [
            re.escape(plain(item.display_name))
            for item in self._pack.manifest.specialists
            if item.role not in (self._turn.specialist, "safety")
        ]
        if self._evidence.ok("consultar_cuenta"):
            # Ya verificada, es su propia cuenta la que se le lee.
            never = [reason for reason in never if reason != "confirms_customer"]
        reasons = [*never, *unproven(flat, self._evidence), *self._invented(text, flat)]
        if any(
            re.search(rf"\b(?:soy|habla|this is|i'm|i am) {n}\b|\b{n} here\b", flat) for n in others
        ):
            reasons.append("wrong_self")
        if _LINK.search(text) or _LINK.search(said):
            reasons.append("link")
        spoken = said if language not in READS else text
        if _OTHER_MONEY.search(plain(text)):
            reasons.append("currency")
        if language not in READS and _NEXT_PERSON.search(text):
            reasons.append("next_person")
        if not _speaks(spoken, language):
            reasons.append("language")
        words = len(text.split())
        if words > MAX_SENTENCE or self._words + words > MAX_TURN:
            reasons.append("too_long")
        verdict = Verdict(_clean(spoken), tuple(dict.fromkeys(reasons)))
        if verdict.ok:
            self._words += words
        return verdict

    def fields(self, output: TurnOutput) -> tuple[list[FieldUpdate], list[str]]:
        """Los datos con respaldo en la conversación, y los nombres de los que se descartan."""
        slots = set()
        for item in self._turn.tool_results:
            offered = item.result.data.get("slots") if item.tool == "ver_horarios" else None
            for slot in offered if isinstance(offered, list) else []:
                if isinstance(slot, dict):
                    slots.add(slot.get("slot_id"))
        kept: list[FieldUpdate] = []
        dropped: list[str] = []
        for update in output.fields_filled:
            if update.name == "visit_slot":
                good = update.value in slots
            elif isinstance(update.value, str):
                found = mentions(update.value)
                known = (self._proven, self._told)
                good = (
                    "número oculto" not in update.value
                    and all(any(_knows(f.numbers, n) for f in known) for n in found.numbers)
                    and all(any(unit in f.units for f in known) for unit in found.units)
                )
            else:
                good = True
            if good:
                kept.append(update)
            else:
                dropped.append(update.name)
        return kept, dropped

    def _sounds_like(self, name: str, known: str | frozenset[str]) -> bool:
        """“Kalle Ormo” por “Calle Olmo”: un nombre traducido desde otro alfabeto no sale idéntico.

        Las cifras de la dirección se comprueban aparte.
        """
        if self._turn.case.language in READS:
            return False
        words = re.findall(r"\w{3,}", known) if isinstance(known, str) else sorted(known)
        own = [word for word in re.findall(r"[^\W\d]{3,}", plain(name)) if word not in _ROADS]
        return bool(own) and all(get_close_matches(word, words, 1, 0.7) for word in own)

    def _misreads(self, flat: str) -> bool:
        """“S, S, 7, 0, 5, 2” no es S-7052."""
        codes = {f"{letter}{one}{two}" for letter, one, two in self._codes}
        flat = re.sub(r"\b(?:uno|one)\b", "1", flat)
        for match in re.finditer(r"\b((?:[a-z]\W{1,2})+)((?:\d\W{0,2}){3,}\d)\b", flat):
            read = re.sub(r"\W", "", match[0])
            if codes and any(code[0] in match[1] for code in codes) and read not in codes:
                return True
        return False

    def _invented(self, text: str, flat: str) -> list[str]:
        reasons = []
        # El número de orden leído en voz alta, “E, diez cuarenta y dos”, no es una hora.
        for letter, first, second in self._codes:
            # También cifra por cifra: “E, uno, cero, cuatro, dos”.
            digits = r"\W{0,2}".join(first + second).replace("1", "(?:1|uno|one)")
            spoken = rf"\b{letter}\W{{1,2}}{digits}\b"
            if re.search(spoken, flat):
                text = re.sub(spoken, f"{letter}-{first}{second}", flat)
        if self._misreads(flat):
            reasons.append("misread")
        if any(self._cents.get(m[1], "00") != "00" for m in _DOLLARS.finditer(flat)):
            reasons.append("rounded")
        said = mentions(text)
        recalls = _RECALLS.search(flat) is not None
        # Lo que propuso quien llama se puede recordar o negar, no afirmar.
        for moment in said.moments:
            repeats = self._told.knows_time(moment) and (recalls or denies(flat, moment.at))
            told_now = _CLOCK.search(flat) and self._proven.is_now(moment)
            if not repeats and not told_now and not self._proven.knows_time(moment):
                reasons.append("time")
        for day, at in zip(said.days, said.days_at, strict=True):
            repeats = day in self._told.days and (recalls or denies(flat, at))
            if not repeats and not self._proven.knows_day(day):
                reasons.append("date")
        timed = {match[1] for match in _TIMED.finditer(flat)}
        money = {match[1] or match[2] for match in _MONEY.finditer(flat)}
        for number in said.numbers:
            found = re.search(rf"\b{number}\b", flat)
            if found and _knows(self._told.numbers, number) and denies(flat, found.start()):
                good = True
            elif number in money:
                good = _knows(self._money.numbers, number)
            elif number in timed:
                good = (recalls and _knows(self._told.numbers | self._proven.numbers, number)) or (
                    f"{number} min" in flat and self._proven.minutes_left(int(number))
                )
            elif found and _COUNTED.search(flat[found.end() :]):
                good = _knows(self._money.numbers | self._told.numbers, number)
            else:
                good = int(number) <= 3 or _knows(self._proven.numbers | self._told.numbers, number)
            if not good:
                reasons.append("money" if number in money else "number")
        for unit in said.units:
            told = not self._turn.case.verified and unit in self._told.units
            if unit not in self._proven.units and not told:
                reasons.append("unit")
        for match in _ADDRESS.finditer(text):
            known = self._written + self._just_said
            if plain(match[0]) not in known and not self._sounds_like(match[0], known):
                reasons.append("address")
        for name in [*_NAME.findall(text), *(m[1] for m in _TECHNICIAN.finditer(text))]:
            if plain(name) not in self._names and not self._sounds_like(name, self._names):
                reasons.append("name")
        return reasons


def _knows(numbers: set[str], number: str) -> bool:
    return (number.lstrip("0") or "0") in numbers


def _clean(text: str) -> str:
    text = _MARKUP.sub("", text)
    text = "".join(c for c in text if unicodedata.category(c) not in ("So", "Cs", "Cf"))
    return " ".join(text.split())


def _speaks(text: str, language: Language) -> bool:
    """Falso solo si la frase está claramente en otro idioma."""
    letters = [c for c in text if c.isalpha()]
    if scripts := _SCRIPTS.get(language):
        names = [unicodedata.name(c, "") for c in letters]
        found = sum(name.startswith(scripts) for name in names)
        if language == "zh" and any(name.startswith(("HIRAGANA", "KATAKANA")) for name in names):
            return False
        # Una dirección en letras latinas dentro de una frase corta no la vuelve de otro idioma.
        return not letters or found >= len(letters) * 0.25
    foreign = sum(not unicodedata.name(c, "").startswith("LATIN") for c in letters)
    if foreign > len(letters) * 0.4:
        return False
    words = re.findall(r"[a-z']+", plain(text))
    scores = {name: sum(word in common for word in words) for name, common in _COMMON.items()}
    best = max(scores.values())
    if scores[language] == 0:
        return best < 2
    return best < 3 or scores[language] * 2 >= best
