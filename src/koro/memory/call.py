"""Memoria de una llamada: expediente, últimos turnos y resumen. RF-09."""

from collections.abc import Sequence
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from koro.agreement import ORDERS, WRITES, agreed, unconfirmed
from koro.contracts import CaseFile, Pack, ToolOutcome, TurnInput, TurnOutput, Utterance
from koro.contracts.case import FieldValue
from koro.contracts.common import Language, Layer, Role, Slug
from koro.contracts.turn import MAX_RECENT_TURNS
from koro.guard import mask

from .fields import merge
from .store import CallState, CallStore

MAX_SUMMARY = 900
"""En letras. Se conserva el comienzo de la llamada, donde está el motivo, y lo más reciente."""
MAX_LINE = 140


class CallMemory:
    """Una por paquete. Todo cambio pasa por `CallStore.change`; nada aquí llama a un modelo."""

    def __init__(self, store: CallStore, pack: Pack) -> None:
        self._store = store
        self._pack = pack

    async def open(self, case: CaseFile, step: Slug = "greet", history: str = "") -> CallState:
        """Al entrar la llamada, o al reconectar: si ya existía, sigue donde estaba."""
        if state := await self._store.get(case.case_id):
            return state
        state = CallState(case=case, step=step, history=history)
        await self._store.put(state)
        return state

    async def get(self, case_id: UUID) -> CallState:
        state = await self._store.get(case_id)
        if state is None:
            raise LookupError(f"no hay llamada {case_id}")
        return state

    async def write(self, case_id: UUID, layer: Layer, **changes: Any) -> CaseFile:
        """Cambios de una capa al expediente. Lanza WriteDenied si el campo no es suyo."""

        def change(state: CallState) -> CallState:
            return state.model_copy(update={"case": state.case.updated_by(layer, **changes)})

        return (await self._store.change(case_id, change)).case

    async def heard(
        self, case_id: UUID, text: str, language: Language, at: datetime | None = None
    ) -> CallState:
        """Lo que dijo la persona, sin PIN, tarjetas ni teléfonos."""

        def change(state: CallState) -> CallState:
            clean = mask(text, expects_pin=state.step == "verify", language=language)
            said = Utterance(speaker="caller", text=clean, language=language, at=at)
            return _with_turn(state, said)

        return await self._store.change(case_id, change)

    async def spoke(
        self, case_id: UUID, role: Role, text: str, at: datetime | None = None
    ) -> CallState:
        def change(state: CallState) -> CallState:
            if not text:
                return state
            said = Utterance(
                speaker="koro", role=role, text=text, language=state.case.language, at=at
            )
            return _with_turn(state, said)

        return await self._store.change(case_id, change)

    async def interrupted(self, case_id: UUID, sounded: str) -> CallState:
        """De lo último que dijo KORO queda solo lo que alcanzó a sonar."""

        def change(state: CallState) -> CallState:
            turns = list(state.turns)
            for i in range(len(turns) - 1, -1, -1):
                if turns[i].speaker == "koro":
                    turns[i] = turns[i].model_copy(update={"text": sounded, "interrupted": True})
                    break
            return state.model_copy(update={"turns": turns})

        return await self._store.change(case_id, change)

    async def learned(self, case_id: UUID, output: TurnOutput) -> CallState:
        """Los datos y el paso de un turno terminado. Va antes de `spoke`."""

        def change(state: CallState) -> CallState:
            fields = merge(self._pack, state.case, output.fields_filled, state.turns)
            asks = output.action is not None and output.action.tool in WRITES
            if asks and agreed(self._pack, state.case, state.turns):
                # El sí fue a lo que ya estaba anotado; un valor nuevo sigue sin confirmar.
                for name in unconfirmed(self._pack, state.case):
                    if fields[name].value == state.case.fields[name].value:
                        fields[name] = fields[name].model_copy(update={"confirmed": True})
            case = state.case.updated_by("specialist", fields=fields)
            return state.model_copy(update={"case": case, "step": output.next_step})

        return await self._store.change(case_id, change)

    async def verified(self, case_id: UUID, outcome: ToolOutcome) -> CallState:
        """Lo que trae un PIN correcto. `verified` lo escribe telefonía."""
        name = self._pack.manifest.identity_field
        return await self._from_tool(case_id, outcome, "verificar_pin", name)

    async def located(self, case_id: UUID, outcome: ToolOutcome) -> CallState:
        """El punto que compartió quien abrió el enlace: vale más que lo que dijo."""
        state = await self.get(case_id)
        if any(a.tool in ORDERS and a.verified for a in state.case.actions):
            # La orden ya salió con otra ubicación: cambiarla aquí las dejaría distintas.
            return state
        return await self._from_tool(case_id, outcome, "pedir_ubicacion", "location")

    async def _from_tool(
        self, case_id: UUID, outcome: ToolOutcome, tool: str, name: str
    ) -> CallState:
        if outcome.tool != tool or outcome.result.status != "ok":
            raise ValueError(f"solo un resultado correcto de {tool} trae {name} al expediente")

        def change(state: CallState) -> CallState:
            value = outcome.result.data.get(name)
            if not isinstance(value, str):
                return state
            found = {name: FieldValue(value=value, source="tool", confirmed=True)}
            case = state.case.updated_by("specialist", fields=state.case.fields | found)
            return state.model_copy(update={"case": case})

        return await self._store.change(case_id, change)

    async def goto(self, case_id: UUID, step: Slug) -> CallState:
        return await self._store.change(
            case_id, lambda state: state.model_copy(update={"step": step})
        )


def turn_input(
    state: CallState,
    *,
    allowed_tools: Sequence[Slug],
    tool_results: Sequence[ToolOutcome] = (),
    examples: Sequence[Utterance] = (),
    tier: Literal["fast", "capable"] = "fast",
) -> TurnInput:
    """Lo que recibe el especialista. La historia solo entra con el PIN verificado."""
    history = state.history if state.case.verified else ""
    return TurnInput(
        specialist=state.case.active_specialist,
        case=state.case,
        manual_step=state.step,
        recent_turns=state.turns,
        summary="\n".join(part for part in (history, state.summary) if part),
        examples=list(examples),
        tool_results=list(tool_results),
        allowed_tools=list(allowed_tools),
        model_tier=tier,
    )


def _with_turn(state: CallState, said: Utterance) -> CallState:
    turns = [*state.turns, said]
    older, turns = turns[:-MAX_RECENT_TURNS], turns[-MAX_RECENT_TURNS:]
    lines = [*state.summary.splitlines(), *(_line(item) for item in older)]
    return state.model_copy(update={"turns": turns, "summary": _shorten(lines)})


def _line(item: Utterance) -> str:
    who = "Persona" if item.speaker == "caller" else "KORO"
    text = " ".join(item.text.split())
    return f"{who}: {text if len(text) <= MAX_LINE else text[: MAX_LINE - 1] + '…'}"


def _shorten(lines: list[str]) -> str:
    """Quita líneas del medio hasta que quepa."""
    kept = [line for line in lines if line != "…"]
    gap = len(kept) < len(lines)
    while len("\n".join(kept)) > MAX_SUMMARY and len(kept) > 3:
        kept.pop(2)
        gap = True
    if gap:
        kept.insert(2, "…")
    return "\n".join(kept)
