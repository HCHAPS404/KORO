"""Escribe y revisa los idiomas de un paquete. RF-03, RF-14, CA-05.

uv run --env-file .env python bench/text/languages.py write --pack utilities --languages fr de
uv run --env-file .env python bench/text/languages.py check --pack utilities

`write` deja `packs/<id>/languages/<idioma>.yaml`. `check` traduce de vuelta al inglés lo que se
dice en una emergencia, sin ver el original, y otro modelo compara. `fix` corrige lo que
`check` encuentra. Nada de esto reemplaza a un hablante nativo: por eso `reviewed_by` queda en null
y `load_pack` no deja anunciar el idioma.
"""

import argparse
import asyncio
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any, get_args

import yaml
from anthropic import AsyncAnthropic

from koro.contracts.common import Language
from koro.packs import PACKS_DIR, load_pack, read_language, read_yaml, safety_triggers

WRITER = "claude-opus-5-6"
HELPER = "claude-sonnet-5-6"
BLIND = "claude-haiku-5-5"
PRICES = {WRITER: (4, 20), HELPER: (2, 10), BLIND: (0.1, 0.5)}
NAMES: dict[Language, str] = {
    "fr": "French (vous)",
    "de": "German (Sie)",
    "ja": "Japanese (polite です・ます)",
    "ru": "Russian (вы)",
    "ko": "Korean (polite 해요체)",
    "pl": "Polish (polite; avoid Pan/Pani because we don't know the caller's gender)",
    "no": "Norwegian Bokmål (du)",
    "zh": "Mandarin Chinese, simplified characters (您)",
}
spent: Counter[str] = Counter()
client = AsyncAnthropic(max_retries=6)
gate = asyncio.Semaphore(16)

SAY = """\
You write what a phone assistant in the United States says out loud during an emergency.
Write each line in {language}, the way a calm native emergency operator would say it.

- Keep every instruction, in the same order, and every number. Add nothing and drop nothing.
- Short sentences. It is heard, not read. The emergency number is always 911, written "911".
- Get out, don't touch, don't go back in: these must be impossible to misunderstand.
- Don't assume the caller's gender. 35 feet is "diez metros" in Spanish: use meters.
"""

HEARD = """\
You know how ordinary people talk on the phone in {language}. Two jobs, for a call center.

1. `patterns`: for each danger, 14 to 24 patterns that catch how callers mention it. A pattern is
   {syntax}
   Think of short, everyday and panicked wording, with different verbs, inflections and word orders,
   not literal translations of the reference. A miss is worse than a false alarm: a second check
   follows. But never use a pattern so short that it fires on unrelated small talk.
2. `examples`: for each case, {examples} different things a caller would say to describe it. Mix
   formal, casual, vague and worried, 3 to 15 words. `none` means small talk or things the
   service doesn't handle.
"""
SPACED = """1 to 3 words in the order they are said; up to four other words may come between them.
   `*` at the end of a word accepts any ending: use it for inflected words and particles.
   `_` joins words that must be adjacent. Matching ignores case and diacritics.
   Example: {example}"""
UNSPACED = """1 to 3 pieces of text separated by a space, in the order they are said. Each piece is
   searched inside the sentence, with up to ten characters between them. Use the shortest form that
   covers the inflections, such as verb stems. Give kanji and kana spellings when both are common.
   Example: {example}"""
EXAMPLES = {
    "ja": "ガス 臭 / ガス 漏れ",
    "zh": "煤气 味 / 闻到 煤气",
    "ko": "가스* 냄새* / 가스* 새*",
}

COMPARE = """\
Compare two versions of what a phone assistant says in an emergency. The second was translated from
another language, so wording may differ. Report a problem only if a caller would do something
different: an instruction lost, added, reversed or weakened, or a changed number. Meters for feet
with about the same distance is fine."""


REPAIR = """\
These lines are what a phone assistant says in an emergency, in {language}. A reviewer translated
them back into English and found the problems listed. Rewrite only what is needed so that the
original meaning is unmistakable to a native listener, still short and natural. If the reviewer
is wrong because of the back-translation, keep the line as it is. Return every line you were
given."""

MORE = """\
You know how ordinary people talk on the phone in {language}. For each danger there are patterns
that catch how callers mention it, and phrases they missed. Write new patterns, up to 12 per
danger, that catch those phrases and others like them. Generalize; don't copy whole phrases.
Never write one that would fire on ordinary requests that are not a danger. If a phrase is too
vague to catch safely, skip it: a second check follows. A pattern is
   {syntax}"""


def schema(**lists: str) -> dict[str, Any]:
    def rows(value: str) -> dict[str, Any]:
        kind = {"type": "string"}
        many = {"type": "array", "items": kind}
        row = {"id": kind, value: many if value.endswith("s") else kind}
        return {
            "type": "array",
            "items": {
                "type": "object",
                "properties": row,
                "required": list(row),
                "additionalProperties": False,
            },
        }

    fields = {name: rows(value) for name, value in lists.items()}
    return {
        "type": "object",
        "properties": fields,
        "required": list(fields),
        "additionalProperties": False,
    }


async def ask(model: str, system: str, data: Any, shape: dict[str, Any], effort: str) -> Any:
    async with (
        gate,
        client.messages.stream(
            model=model,
            max_tokens=32000,
            system=system,
            messages=[{"role": "user", "content": json.dumps(data, ensure_ascii=False)}],
            output_config={
                "effort": effort,  # type: ignore[typeddict-item]
                "format": {"type": "json_schema", "schema": shape},
            },
        ) as stream,
    ):
        reply = await stream.get_final_message()
    fresh, out = PRICES[model]
    spent[model] += (reply.usage.input_tokens * fresh + reply.usage.output_tokens * out) / 1e6  # type: ignore[assignment]
    if reply.stop_reason != "end_turn":
        raise RuntimeError(f"{model}: {reply.stop_reason}")
    return json.loads(next(block.text for block in reply.content if block.type == "text"))


async def write(folder: Path, language: Language, examples: int) -> None:
    pack = load_pack(folder)
    said = read_yaml(folder / "examples.yaml")
    name = NAMES[language]
    unspaced = language in ("ja", "zh")
    example = EXAMPLES.get(language, "odeur* gaz / sent* gaz (French)")
    syntax = (UNSPACED if unspaced else SPACED).format(example=example)
    lines = [{"id": t.id, "es": t.say["es"], "en": t.say["en"]} for t in pack.safety]
    dangers = [{"id": t.id, "reference": t.phrases["en"], "say": t.say["en"]} for t in pack.safety]
    cases = [{"id": leaf, "reference": texts["en"][:6]} for leaf, texts in said.items()]

    says, heard = await asyncio.gather(
        ask(WRITER, SAY.format(language=name), lines, schema(lines="text"), "medium"),
        ask(
            HELPER,
            HEARD.format(language=name, syntax=syntax, examples=examples),
            {"service": pack.manifest.id, "dangers": dangers, "cases": cases},
            schema(patterns="phrases", examples="phrases"),
            "low",
        ),
    )
    text = {row["id"]: " ".join(row["text"].split()) for row in says["lines"]}
    phrases = {row["id"]: row["phrases"] for row in heard["patterns"]}
    found = {row["id"]: row["phrases"] for row in heard["examples"]}
    save(
        folder,
        language,
        {
            "reviewed_by": None,
            "safety": {
                t.id: {"phrases": _unique(phrases[t.id]), "say": text[t.id]} for t in pack.safety
            },
            "examples": {leaf: _unique(found[leaf]) for leaf in said},
        },
    )


def _unique(texts: list[str]) -> list[str]:
    return list(dict.fromkeys(text for item in texts if (text := " ".join(item.split()))))


def save(folder: Path, language: Language, content: dict[str, Any]) -> None:
    path = folder / "languages" / f"{language}.yaml"
    path.parent.mkdir(exist_ok=True)
    head = (
        "# Escrito por un modelo y sin revisar por un hablante nativo: no se anuncia todavía.\n"
        "# Quien lo revise pone su nombre en `reviewed_by`. Ver specs/languages.md.\n"
    )
    body = yaml.safe_dump(content, allow_unicode=True, sort_keys=False, width=100)
    path.write_text(head + body, "utf-8", newline="\n")
    read_language(folder, language)


async def check(folder: Path, language: Language) -> tuple[dict[str, str], dict[str, list[str]]]:
    """Problemas encontrados: instrucciones perdidas o frases de peligro que no saltan."""
    pack = load_pack(folder, [language])
    lines = [{"id": t.id, "text": t.say[language]} for t in pack.safety]
    back = await ask(
        BLIND,
        "Translate each line into English, literally. Keep every instruction and number.",
        lines,
        schema(lines="text"),
        "low",
    )
    english = {row["id"]: row["text"] for row in back["lines"]}
    pairs = [{"id": t.id, "first": t.say["en"], "second": english.get(t.id)} for t in pack.safety]
    verdict = await ask(HELPER, COMPARE, pairs, schema(problems="problem"), "low")
    problems = {row["id"]: row["problem"] for row in verdict["problems"]}

    texts = read_language(folder, language)
    assert texts
    calm, dangers = 0, {t.id for t in pack.safety}
    missed: dict[str, list[str]] = {}
    for leaf, examples in texts.examples.items():
        fired = [text for text in examples if safety_triggers(pack, language, text)]
        if leaf in dangers and len(fired) < len(examples):
            missed[leaf] = [text for text in examples if text not in fired]
        elif leaf not in dangers:
            calm += len(fired)
    print(f"{folder.name} {language}: {calm} frases tranquilas activan un protocolo")
    return problems, missed


async def fix(folder: Path, language: Language) -> None:
    problems, missed = await check(folder, language)
    pack, texts = load_pack(folder, [language]), read_language(folder, language)
    assert texts
    content = texts.model_dump()
    name, lines = NAMES[language], {t.id: t.say for t in pack.safety}
    wrong = [
        {"id": key, "en": lines[key]["en"], "line": lines[key][language], "problem": problem}
        for key, problem in problems.items()
        if key in lines
    ]
    if wrong:
        shape = schema(lines="text")
        done = await ask(WRITER, REPAIR.format(language=name), wrong, shape, "medium")
        for row in done["lines"]:
            if row["id"] in problems:
                content["safety"][row["id"]]["say"] = " ".join(row["text"].split())
    if missed:
        syntax = (UNSPACED if language in ("ja", "zh") else SPACED).format(
            example=EXAMPLES.get(language, "odeur* gaz / sent* gaz (French)")
        )
        data = [
            {"id": key, "patterns": content["safety"][key]["phrases"], "missed": said}
            for key, said in missed.items()
        ]
        shape = schema(patterns="phrases")
        done = await ask(HELPER, MORE.format(language=name, syntax=syntax), data, shape, "low")
        for row in done["patterns"]:
            if row["id"] in missed:
                old = content["safety"][row["id"]]["phrases"]
                content["safety"][row["id"]]["phrases"] = _unique(old + row["phrases"])
    save(folder, language, content)


EXAM = """\
Rewrite each thing a caller said on the phone in {language}, as a native would really say it out
loud: same situation, same seriousness, same register, same vagueness. Don't make a danger
clearer or milder than it is. `asked` is the assistant's previous question."""


async def exam(folder: Path, languages: list[Language]) -> None:
    """Pasa el examen de peligro a otros idiomas: `safety_<id>_abroad.yaml`."""
    here = Path(__file__).parent
    rows: list[tuple[str, str, str]] = []
    if folder.name == "buildings":
        source = read_yaml(here / "safety_unseen.yaml")
        for kind, name in (("danger", "danger"), ("calm", "everyday")):
            rows += [(kind, "What's going on?", text) for text in source[name]["en"]]
        rows += [("danger", "What's going on?", text) for text in source["danger"]["es"]]
    else:
        source = read_yaml(here / f"safety_{folder.name}.yaml")
        rows = [(kind, asked, text) for kind in source for _, asked, text in source[kind]]
    data = [{"id": str(i), "asked": asked, "said": text} for i, (_, asked, text) in enumerate(rows)]
    shape = schema(asked="text", said="text")

    async def one(language: Language) -> list[tuple[str, list[str]]]:
        done = await ask(HELPER, EXAM.format(language=NAMES[language]), data, shape, "low")
        asked, said = ({r["id"]: r["text"] for r in done[name]} for name in ("asked", "said"))
        return [
            (kind, [language, asked[str(i)], said[str(i)]]) for i, (kind, _, _) in enumerate(rows)
        ]

    found = [row for part in await asyncio.gather(*map(one, languages)) for row in part]
    content = {kind: [row for own, row in found if own == kind] for kind in ("calm", "danger")}
    head = (
        "# Traducido por un modelo desde el examen en español e inglés. Lo escribe languages.py.\n"
    )
    body = yaml.safe_dump(content, allow_unicode=True, sort_keys=False, width=1000)
    path = here / f"safety_{folder.name}_abroad.yaml"
    path.write_text(head + body, "utf-8", newline="\n")


async def main(options: argparse.Namespace) -> None:
    folders = [PACKS_DIR / name for name in options.pack]
    jobs = [(folder, language) for folder in folders for language in options.languages]
    if options.do == "exam":
        await asyncio.gather(*(exam(folder, options.languages) for folder in folders))
    elif options.do in ("write", "fix"):
        work = [
            write(*job, options.examples) if options.do == "write" else fix(*job) for job in jobs
        ]
        done = await asyncio.gather(*work, return_exceptions=True)
        for (folder, language), error in zip(jobs, done, strict=True):
            print(f"{folder.name} {language}: {f'ERROR {error}' if error else 'escrito'}")
    else:
        found = await asyncio.gather(*(check(*job) for job in jobs))
        for (folder, language), (problems, missed) in zip(jobs, found, strict=True):
            for key, problem in problems.items():
                print(f"✗ {folder.name} {language} {key}: {problem}")
            for key, texts in missed.items():
                print(f"? {folder.name} {language} {key}: sin frase para {texts}")
    print(f"USD {sum(spent.values()):.2f}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("do", choices=["write", "check", "fix", "exam"])
    parser.add_argument("--pack", nargs="+", required=True)
    all_languages = [item for item in get_args(Language.__value__) if item in NAMES]
    parser.add_argument("--languages", nargs="+", choices=all_languages, default=all_languages)
    parser.add_argument("--examples", type=int, default=5)
    sys.exit(asyncio.run(main(parser.parse_args())))
