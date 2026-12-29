"""Lee el JSON mientras llega y suelta cada frase apenas está completa."""

import re
from typing import Any

from pydantic_core import from_json

# Corta tras el punto solo si sigue algo que no es minúscula: “9 a. m. del martes” queda entera.
# El japonés y el chino no dejan espacio después del punto.
# “Sr. García” tampoco se corta.
_END = re.compile(
    r"(?<!\b[SDJ]r)(?<!\b[SD]ra)(?<!\bM[rs])(?<!\bMrs)(?<!\bSt)"
    r"[.!?…]+[\"”»)]*\s+(?=[^\sa-zß-öø-ÿąćęłńœśźżа-яё])"
    # “am 4. Januar”: el alemán escribe el día con punto.
    r"(?!(?<=\d\. )(?:Jan|Feb|Mär|Apr|Mai|Jun|Jul|Aug|Sep|Okt|Nov|Dez|Stock|Etage))"
    r"|[。！？]+[」』”]*"
)


class TurnReader:
    def __init__(self) -> None:
        self.header: dict[str, Any] | None = None
        """confidence, handoff_request y action, cuando ya están completos."""
        self._raw = ""
        self._sent = 0

    @property
    def raw(self) -> str:
        return self._raw

    def feed(self, text: str) -> list[str]:
        """Frases nuevas y completas de `say`."""
        self._raw += text
        try:
            data = from_json(self._raw, allow_partial="trailing-strings")
        except ValueError:
            return []
        # Con `say` a la vista, todo lo anterior ya se cerró.
        if not isinstance(data, dict) or "say" not in data:
            return []
        if self.header is None:
            self.header = {name: data.get(name) for name in ("confidence", "handoff_request")}
            self.header["action"] = data.get("action")
        return self._sentences(str(data["say"]), closed="fields_filled" in data)

    def rest(self, say: str) -> list[str]:
        """Lo que falte por decir cuando el JSON ya terminó."""
        return self._sentences(say, closed=True)

    def _sentences(self, say: str, *, closed: bool) -> list[str]:
        found = []
        while match := _END.search(say, self._sent):
            found.append(say[self._sent : match.end()].strip())
            self._sent = match.end()
        if closed and say[self._sent :].strip():
            found.append(say[self._sent :].strip())
            self._sent = len(say)
        return found
