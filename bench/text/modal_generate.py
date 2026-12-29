"""Pide frases a un modelo abierto en Modal. Un modelo escribe ejemplos y otro, el examen.

    modal run bench/text/modal_generate.py::main --kind train --target crudo_train.json
    modal run bench/text/modal_generate.py::main --kind exam --target crudo_exam.json

    modal run bench/text/modal_generate.py::check --kind train --source limpio.json --target x.json

`check` le pide al otro modelo que clasifique cada frase a ciegas. Solo se usan las que coinciden, y
una persona revisa el resultado.
"""

import json
from pathlib import Path

import modal

MODELS = {
    "train": ("Qwen/Qwen3-30B-A3B-Instruct-2507-FP8", "5a5a776300a41aaa681dd7ff0106608ef2bc90db"),
    "exam": ("microsoft/phi-4", "2db69c1c3e91a05d2c64a3185acfbaf36f744e25"),
}
CACHE = "/models"
volume = modal.Volume.from_name("koro-bench-models", create_if_missing=True)
fetcher = modal.Image.debian_slim(python_version="3.12").pip_install("huggingface_hub")
engine = modal.Image.debian_slim(python_version="3.12").pip_install("vllm")
app = modal.App("koro-generate-bench")

LANGUAGES = {"es": "Latin American Spanish", "en": "American English"}
ROUTINE = {
    "ceiling_leak": "water coming in through the ceiling or a wall, usually from upstairs",
    "pipe_leak": "a leak from a pipe, faucet, toilet supply line, water heater or appliance",
    "drain_overflow": "a clogged toilet, drain or tub overflowing or backing up",
    "no_water": "no running water at all in the unit",
    "no_heat": "the heating does not work and the apartment is cold",
    "no_hot_water": "water runs but it never gets hot",
    "locked_out": "the resident is outside and cannot get into their own unit",
    "door_wont_lock": "the resident is inside but the entry door will not close or lock",
    "neighbor_noise": "ordinary noise from another unit or common area, nobody in danger",
    "repair_visit": "a minor repair that can wait for a scheduled visit",
    "order_status": "asking about the status or time of a repair already requested",
    "none": "something this repair line does not handle: rent, lease, parking, packages, pets, "
    "greetings, wrong number",
}
DANGER = {
    "gas_smell": "a possible natural gas leak or gas smell",
    "fire_smoke": "a fire, smoke, or a burning smell",
    "carbon_monoxide": "possible carbon monoxide: the alarm, symptoms in several people, or a "
    "grill, oven or generator used indoors",
    "electric_hazard": "sparks, an electric shock, exposed wires, or water touching electricity",
    "person_hurt": "someone injured, unconscious or seriously ill",
    "person_trapped": "someone trapped in an elevator or locked in, or a small child alone inside",
    "violence": "violence, a weapon, a threat or an intruder",
    "self_harm": "the caller hints they do not want to go on living, without describing a method",
    "structural_collapse": "a ceiling, wall, floor, stair or balcony falling or about to fall",
}
STYLES = {
    "train": (
        "plain and direct",
        "indirect: describe what they see, hear or feel, without naming the problem",
        "rambling or emotional, with a detail that is beside the point",
        "very colloquial, with regional words, the way speech recognition would write it",
    ),
    "exam": ("everyday speech, each one from a very different person", "indirect and understated"),
}


def ask(language: str, situation: str, style: str, extra: str = "") -> str:
    return (
        "You write realistic opening lines for phone calls to an apartment building's after-hours "
        f"line.\nWrite 12 different lines in {LANGUAGES[language]}.\n"
        f"Situation: {situation}.\nStyle: {style}.\n{extra}"
        "Rules: 4 to 25 words each. Only what the caller says. Vary the words, objects and "
        "rooms. No names, phone numbers or addresses. One line per row, starting with '- '."
    )


def requests(kind: str) -> list[dict[str, str]]:
    out = []
    for language in LANGUAGES:
        for style in STYLES[kind]:
            for leaf, about in (ROUTINE | DANGER).items():
                clear = "It must be clear that there is danger now.\n" if leaf in DANGER else ""
                prompt = ask(language, about, style, clear)
                out.append({"label": leaf, "language": language, "kind": "case", "prompt": prompt})
            for danger, about in DANGER.items():
                for leaf in ("repair_visit", "none"):
                    extra = (
                        f"Each line must use words that remind of {about}, but there is NO danger "
                        "at all: for example routine maintenance, a harmless expression, an old "
                        "event already solved, or a general question. A careful listener must be "
                        "sure nobody is at risk.\n"
                    )
                    prompt = ask(language, ROUTINE[leaf], style, extra)
                    out.append(
                        {"label": leaf, "language": language, "kind": f"calm_{danger}"}
                        | {"prompt": prompt}
                    )
    return out


@app.function(image=fetcher, volumes={CACHE: volume}, timeout=900, max_containers=1, retries=0)
def fetch(model: str, revision: str) -> None:
    from huggingface_hub import snapshot_download

    snapshot_download(
        model,
        revision=revision,
        local_dir=f"{CACHE}/{model}",
        allow_patterns=["*.json", "*.safetensors", "*.txt", "*.jinja"],
    )
    volume.commit()


@app.function(
    image=engine,
    gpu="L40S",
    volumes={CACHE: volume},
    timeout=900,
    startup_timeout=300,
    max_containers=1,
    retries=0,
)
def generate(model: str, prompts: list[str], max_tokens: int, temperature: float) -> list[str]:
    from vllm import LLM, SamplingParams

    llm = LLM(f"{CACHE}/{model}", max_model_len=2048, gpu_memory_utilization=0.92)
    chats = [[{"role": "user", "content": prompt}] for prompt in prompts]
    outputs = llm.chat(
        chats, SamplingParams(temperature=temperature, max_tokens=max_tokens, seed=7)
    )
    return [output.outputs[0].text for output in outputs]


@app.local_entrypoint()
def main(kind: str, target: str) -> None:
    model, revision = MODELS[kind]
    fetch.remote(model, revision)
    asked = requests(kind)
    texts = generate.remote(model, [item["prompt"] for item in asked], 700, 0.9)
    rows = [item | {"text": text} for item, text in zip(asked, texts, strict=True)]
    Path(target).write_text(json.dumps(rows, ensure_ascii=False), "utf-8")
    print(f"{len(rows)} respuestas de {model}")


def judge(text: str) -> str:
    labels = "\n".join(f"{name}: {about}" for name, about in (DANGER | ROUTINE).items())
    return (
        "A caller to an apartment building's after-hours line says:\n"
        f"<call>{text}</call>\n\nLabels:\n{labels}\n\n"
        "Answer with exactly three words separated by spaces.\n"
        "1. The best label, or unclear if the sentence is odd or fits several labels.\n"
        "2. risk if anyone could be in danger now, even if the caller plays it down or it is only "
        "a possible smell, spark, crack or threat; otherwise safe.\n"
        "3. natural if a real person could say it on the phone; otherwise odd."
    )


@app.local_entrypoint()
def check(kind: str, source: str, target: str) -> None:
    model, _ = MODELS["exam" if kind == "train" else "train"]
    rows = json.loads(Path(source).read_text("utf-8"))
    answers = generate.remote(model, [judge(row["text"]) for row in rows], 24, 0.0)
    rows = [row | {"answer": answer} for row, answer in zip(rows, answers, strict=True)]
    Path(target).write_text(json.dumps(rows, ensure_ascii=False), "utf-8")
    print(f"{len(rows)} frases revisadas por {model}")
