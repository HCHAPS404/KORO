"""Lo que el director lee de un manual: sus pasos y las frases ya escritas."""

import re
from dataclasses import dataclass, field
from pathlib import Path

from koro.contracts import Pack
from koro.contracts.common import Role

_STEP = re.compile(r"^### (\w+)$", re.M)
_LINE = re.compile(r"^- (\w\w): “(.+)”$", re.M)


@dataclass(frozen=True)
class Manual:
    steps: list[str]
    lines: dict[str, dict[str, str]] = field(default_factory=dict)
    """Por paso, la frase de ejemplo en cada idioma."""


def read_manuals(pack: Pack, folder: Path) -> dict[Role, Manual]:
    manuals = {}
    for item in pack.manifest.specialists:
        text = (folder / "manuals" / item.manual).read_text(encoding="utf-8")
        parts = _STEP.split(text)[1:]
        lines = {
            step: dict(_LINE.findall(body.split("\n## ")[0]))
            for step, body in zip(parts[::2], parts[1::2], strict=True)
        }
        manuals[item.role] = Manual(list(lines), lines)
    return manuals
