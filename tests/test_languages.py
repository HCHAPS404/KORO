"""Los ocho idiomas que no son español ni inglés. RF-03, RF-08, RF-11, RNF-05."""

import asyncio
import re
import shutil
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast, get_args

import pytest
from anthropic import AsyncAnthropic
from test_agreement import case as leak_case

from koro.agreement import agreed, says_yes
from koro.contracts import CaseFile, FieldUpdate, TurnInput, Utterance
from koro.contracts.case import FieldValue
from koro.contracts.common import Language
from koro.guard import Glosser, Guard
from koro.guard.fallback import PHRASES
from koro.guard.gloss import needs_gloss
from koro.guard.incoming import HIDDEN, mask
from koro.memory.fields import merge
from koro.packs import PACKS_DIR, PackError, load_pack, read_language, safety_triggers
from koro.specialists import Header

pytestmark = pytest.mark.anyio

ALL: tuple[Language, ...] = get_args(Language.__value__)
assert len(ALL) == 10
ABROAD = [language for language in ALL if needs_gloss(language)]
PACKS = sorted(path.parent.name for path in PACKS_DIR.glob("*/pack.yaml"))
FOLDER = PACKS_DIR / "buildings"
NOW = datetime.fromisoformat("2027-01-04T21:30:00-05:00")
PACK = load_pack(FOLDER, ABROAD)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.mark.parametrize("name", PACKS)
def test_every_pack_has_the_ten_languages(name: str) -> None:
    pack = load_pack(PACKS_DIR / name, ABROAD)
    for trigger in pack.safety:
        for language in ALL:
            assert trigger.phrases[language], (trigger.id, language)
            assert "911" in trigger.say[language] or "988" in trigger.say[language]


@pytest.mark.parametrize("name", PACKS)
def test_nobody_hears_a_language_without_a_native_review(name: str, tmp_path: Path) -> None:
    folder = shutil.copytree(PACKS_DIR / name, tmp_path / name)
    unreviewed = [lang for lang in ABROAD if not cast(Any, read_language(folder, lang)).reviewed_by]
    manifest = folder / "pack.yaml"
    text = manifest.read_text(encoding="utf-8")
    for language in unreviewed:
        more = re.sub(r"^languages: \[.*\]$", f"languages: [es, en, {language}]", text, flags=re.M)
        assert more != text
        manifest.write_text(more, encoding="utf-8")
        with pytest.raises(PackError, match="hablante nativo"):
            load_pack(folder)


@pytest.mark.parametrize("phrases", PHRASES.values(), ids=PHRASES.keys())
def test_every_fallback_exists_in_every_language(phrases: dict[Language, str]) -> None:
    assert set(phrases) == set(ALL)


@pytest.mark.parametrize(
    ("language", "said", "expected"),
    [
        ("ja", "台所でガスの臭いがします", "gas_smell"),
        ("zh", "厨房里有很重的煤气味", "gas_smell"),
        ("ko", "가스 냄새가 나요", "gas_smell"),
        ("fr", "ça sent le gaz dans la cuisine", "gas_smell"),
    ],
)
def test_dangers_without_spaces_between_words(language: Language, said: str, expected: str) -> None:
    assert expected in safety_triggers(PACK, language, said)


@pytest.mark.parametrize(
    ("language", "said"),
    [
        ("ja", "一二三四です"),
        ("zh", "是一二三四"),
        ("ko", "일 이 삼 사예요"),
        ("de", "eins zwei drei vier"),
        ("ru", "один два три четыре"),
        ("pl", "jeden dwa trzy cztery"),
        ("no", "en to tre fire"),
        ("fr", "un deux trois quatre"),
    ],
)
def test_a_spoken_pin_never_reaches_the_model(language: Language, said: str) -> None:
    assert HIDDEN in mask(said, expects_pin=True, language=language)


@pytest.mark.parametrize("answer", ["Nein, das stimmt nicht", "いいえ、違います", "아니요", "不对"])
def test_a_no_abroad_is_not_a_yes(answer: str) -> None:
    assert not says_yes(answer)


def talk(language: Language, read: str, answer: str) -> list[Utterance]:
    return [
        Utterance(speaker="koro", role="dispatch", text=read, language=language),
        Utterance(speaker="caller", text=answer, language=language),
    ]


def leaking(source: str) -> CaseFile:
    case = leak_case()
    fields = case.fields | {"leak_source": FieldValue(value=source, source="caller")}
    return case.model_copy(update={"fields": fields})


@pytest.mark.parametrize(
    ("language", "source", "read", "answer"),
    [
        ("ko", "화장실 천장", "화장실 천장에서 물이 새는 거 맞으세요?", "네, 맞아요"),
        ("ja", "浴室の天井", "浴室の天井からの水漏れで、よろしいですか。", "はい、合っています"),
        ("zh", "浴室天花板", "是浴室天花板漏水，对吗？", "对，没错"),
        ("fr", "ne sait pas", "Je crée la demande pour la fuite, c'est bien ça ?", "Oui, c'est ça"),
    ],
)
def test_reading_it_back_and_a_yes_confirm_it_abroad(
    language: Language, source: str, read: str, answer: str
) -> None:
    assert agreed(PACK, leaking(source), talk(language, read, answer))


def test_a_yes_does_not_confirm_what_was_not_read_abroad() -> None:
    said = talk("ja", "登録してもよろしいですか。", "はい、お願いします")
    assert not agreed(PACK, leaking("台所の床"), said)


@pytest.mark.parametrize(
    ("answer", "written"),
    [("No", True), ("No idea, I'm not a plumber", False), ("Weiß ich nicht, kein Fachmann", False)],
)
def test_a_doubt_is_not_a_denied_danger(answer: str, written: bool) -> None:
    case = leak_case("near_electricity")
    update = [FieldUpdate(name="near_electricity", value=False, confirmed=False)]
    fields = merge(PACK, case, update, talk("en", "Is the water still coming?", answer))
    assert ("near_electricity" in fields) is written


class FakeTranslator:
    """Traduce con una tabla. Lo que no está tarda demasiado."""

    def __init__(self, table: dict[str, str]) -> None:
        self.table, self.asked = table, 0
        self.messages = self

    async def create(self, **sent: Any) -> Any:
        self.asked += 1
        line = sent["messages"][0]["content"].split("<line>\n")[1].removesuffix("\n</line>")
        if line not in self.table:
            await asyncio.sleep(5)
        block = SimpleNamespace(type="text", text=self.table[line])
        return SimpleNamespace(content=[block], stop_reason="end_turn")


def glosser(table: dict[str, str]) -> tuple[Glosser, FakeTranslator]:
    client = FakeTranslator(table)
    return Glosser(cast(AsyncAnthropic, client), seconds=0.05), client


async def test_a_translation_is_paid_once_and_a_slow_one_is_none() -> None:
    gloss, client = glosser({"Bonjour": "Hello"})
    assert await gloss.english("Bonjour") == await gloss.english("Bonjour") == "Hello"
    assert client.asked == 1
    assert await gloss.english("Autre chose") is None


def heard(language: Language, said: str) -> TurnInput:
    return TurnInput(
        specialist="dispatch",
        case=leak_case().model_copy(update={"language": language, "verified": True}),
        manual_step="call_technician",
        recent_turns=[Utterance(speaker="caller", text=said, language=language)],
        summary="Persona: Bonjour",
        allowed_tools=[],
    )


async def test_the_turn_keeps_both_languages() -> None:
    gloss, _ = glosser({"Bonjour": "Hello", "Merci": "Thanks", "techo del baño": "bathroom roof"})
    both = await gloss.turn(heard("fr", "Merci"), ())
    assert both.recent_turns[0].text == "Merci / Thanks"
    assert both.summary == "Persona: Bonjour / Hello"
    assert both.case.fields["leak_source"].value == "techo del baño / bathroom roof"


@pytest.mark.parametrize(
    ("said", "english", "reasons"),
    [
        ("Le technicien est en route.", "The technician is on the way.", ("technician_on_way",)),
        ("J'attends encore le technicien.", "I'm still waiting for the technician.", ()),
        ("J'attends encore le technicien.", None, ("unread",)),
        ("La facture est de vingt euros.", "The bill is 20 euros.", ("currency",)),
    ],
)
def test_the_translation_is_checked_and_the_original_sounds(
    said: str, english: str | None, reasons: tuple[str, ...]
) -> None:
    guard = Guard(PACK, FOLDER)
    verdict = guard.review(heard("fr", "Merci"), Header(0.9, None, None, "m"), NOW).sentence(
        said, english
    )
    assert set(reasons) <= set(verdict.reasons)
    assert verdict.ok is not bool(reasons)
    assert verdict.text == said
