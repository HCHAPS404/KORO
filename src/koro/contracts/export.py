"""Escribe los contratos como JSON Schema: python -m koro.contracts.export [--check]"""

import argparse
import json
from pathlib import Path

from pydantic import BaseModel

from . import (
    CaseFile,
    KoroEvent,
    Pack,
    ToolCompletion,
    ToolRequest,
    ToolResult,
    TurnInput,
    TurnOutput,
)

EXPORTED: tuple[type[BaseModel], ...] = (
    CaseFile,
    TurnInput,
    TurnOutput,
    KoroEvent,
    Pack,
    ToolRequest,
    ToolResult,
    ToolCompletion,
)
DEFAULT_DIR = Path(__file__).resolve().parents[3] / "contracts" / "schema"


def render() -> dict[str, str]:
    return {
        f"{model.__name__}.json": json.dumps(
            model.model_json_schema(), indent=2, ensure_ascii=False
        )
        + "\n"
        for model in EXPORTED
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="falla si hay esquemas viejos")
    parser.add_argument("--dir", type=Path, default=DEFAULT_DIR)
    args = parser.parse_args()
    out: Path = args.dir
    expected = render()

    if args.check:
        found = {p.name: p.read_text(encoding="utf-8") for p in out.glob("*.json")}
        stale = sorted(n for n in expected.keys() | found.keys() if expected.get(n) != found.get(n))
        if stale:
            print("Esquemas desactualizados:", ", ".join(stale))
        return int(bool(stale))

    out.mkdir(parents=True, exist_ok=True)
    for name, text in expected.items():
        (out / name).write_text(text, encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
