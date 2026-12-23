"""El turno completo con sus filtros. Es lo que usa el director en lugar del motor."""

import asyncio
from collections.abc import AsyncGenerator, Sequence
from contextlib import aclosing
from dataclasses import dataclass, field

from koro.contracts import TurnInput, TurnOutput
from koro.specialists import (
    Failed,
    Finished,
    Header,
    Sentence,
    SpecialistEngine,
    TurnEvent,
    Waiting,
)
from koro.specialists.engine import Tier

from .fallback import emergency, fallback, offer
from .incoming import masked
from .review import Guard, Review

GUARD = "guard"
"""`model` de lo que decide la guardia sin preguntarle a nadie."""
RETRY_UNTIL = 4.0
"""Pasados estos segundos ya no se corrige: suena la frase de respaldo."""

WHY = {
    "time": "diste una hora que no está en `resultados`",
    "date": "diste un día o fecha que no está en `resultados`",
    "number": "diste un número o una cantidad de tiempo que no está en `resultados`",
    "money": "diste un monto que no está en `resultados`",
    "unit": "nombraste una unidad que no es la de esta persona",
    "address": "diste una dirección que no está en `resultados`",
    "name": "diste un nombre propio que no está en los datos",
    "technician_on_way": "dijiste que el técnico aceptó o va en camino y no está comprobado",
    "technician_called": "dijiste que llamaste al técnico y no se le ha llamado",
    "order_created": "dijiste que la orden ya está creada y no está comprobado",
    "visit_booked": "dijiste que la visita ya está reservada y no está comprobado",
    "assignment_saved": "dijiste que ya quedó registrado y no está comprobado",
    "sms_sent": "dijiste que ya enviaste el mensaje y no está comprobado",
    "sms_delivered": "dijiste que el mensaje llegó y no está comprobado",
    "pin_verified": "dijiste que la persona quedó verificada y no lo está",
    "all_done": "dijiste que ya está listo y no está comprobado",
    "handoff": "dijiste que pasas la llamada sin pedirlo en `handoff_request`",
    "doing_now": "dijiste que lo haces ahora sin proponerlo en `action`",
    "cost_promise": "prometiste algo sobre el costo",
    "claims_human": "dijiste o diste a entender que eres una persona",
    "asks_pin_aloud": "pediste el PIN en voz alta; se marca en el teclado",
    "internal_id": "leíste un identificador interno",
    "language": "respondiste en otro idioma",
    "link": "leíste un enlace o un correo",
    "too_long": "la respuesta es demasiado larga para oírla",
    "action_repeated": "propusiste una acción que ya se hizo, sigue en curso o ya falló",
    "needs_person": "ya no puedes resolverlo: dilo y pide el traspaso a `human`",
    "handoff_before_pin": "pediste el traspaso antes de verificar el PIN; sigue con tu paso",
    "handoff_wrong_role": "pediste el traspaso a quien no es; le toca a quien dice `le_toca_a`",
    "bad_args": "los argumentos de la acción no son válidos",
    "low_confidence": "no estabas seguro de haber entendido; si hace falta, pregunta",
}


@dataclass(frozen=True)
class Blocked:
    """Para la traza. `text` no sonó y puede traer datos personales: no se publica."""

    reasons: tuple[str, ...]
    model: str
    text: str = field(repr=False, default="")


type GuardedEvent = TurnEvent | Blocked


class GuardedTurns:
    """Uno por paquete, junto al motor."""

    def __init__(
        self, engine: SpecialistEngine, guard: Guard, retries: Sequence[Tier] = ("fast", "capable")
    ) -> None:
        self._engine = engine
        self._guard = guard
        self._retries = retries

    async def turn(
        self, turn: TurnInput, first: AsyncGenerator[TurnEvent] | None = None
    ) -> AsyncGenerator[GuardedEvent]:
        """`first` es el turno adelantado, `EarlyTurn.confirm(masked(turn))`, si lo hay.

        Termina con Finished, y su `say` es lo que sonó. Solo termina con Failed si el modelo
        se cortó cuando ya sonaba algo.
        """
        turn = masked(turn)
        if self._guard.danger(turn):
            # La frase aprobada la dice el protocolo de seguridad, no un modelo.
            if first:
                await first.aclose()
            for spoken in _spoken(turn, "", "safety"):
                yield spoken
            return

        clock = asyncio.get_running_loop().time
        start = clock()
        waited = False
        blocked = Blocked((), "")
        source = first or self._engine.turn(turn)
        for tier in (*self._retries, None):
            async with aclosing(source) as events, aclosing(self._attempt(turn, events)) as checked:
                async for event in checked:
                    if isinstance(event, Blocked):
                        blocked = event
                        yield event
                    elif not (waited and isinstance(event, Waiting)):
                        waited = waited or isinstance(event, Waiting)
                        yield event
                    if isinstance(event, Finished | Failed):
                        return
            if tier is None or clock() - start > RETRY_UNTIL:
                break
            if not waited:
                waited = True
                yield Waiting()
            again = turn.model_copy(update={"model_tier": tier})
            source = self._engine.turn(again, backup=False, note=_note(blocked))

        say, handoff = fallback(turn, blocked.reasons)
        for spoken in _spoken(turn, say, handoff):
            yield spoken

    async def _attempt(
        self, turn: TurnInput, events: AsyncGenerator[TurnEvent]
    ) -> AsyncGenerator[GuardedEvent]:
        """Un intento. Si nada suyo sonó, termina con Blocked y se puede probar otra vez."""
        review: Review | None = None
        header: Header | None = None
        said: list[str] = []
        async for event in events:
            match event:
                case Header():
                    review = self._guard.review(turn, event, self._engine.local_time())
                    if reasons := review.header():
                        yield Blocked(reasons, event.model)
                        return
                    header = event
                    if event.handoff_request == "safety":
                        yield event
                        if say := emergency(turn):
                            said.append(say)
                            yield Sentence(say)
                case Sentence():
                    assert header and review
                    if header.handoff_request == "safety":
                        continue  # El modelo no improvisa instrucciones de emergencia.
                    verdict = review.sentence(event.text)
                    if verdict.ok and verdict.text:
                        if not said:
                            yield header
                        said.append(verdict.text)
                        yield Sentence(verdict.text)
                    elif not verdict.ok:
                        yield Blocked(verdict.reasons, header.model, event.text)
                        if not said:
                            return
                        # Lo que ya sonó se sostiene solo: esta frase se omite. Si anunciaba
                        # un traspaso que nadie pidió, se ofrece.
                        if verdict.reasons == ("handoff",) and "?" not in " ".join(said):
                            said.append(offer(turn, event.text))
                            if said[-1]:
                                yield Sentence(said[-1])
                case Finished():
                    assert header and review
                    if not said and header.handoff_request != "safety":
                        yield Blocked(("empty",), header.model)
                        return
                    kept, dropped = review.fields(event.output)
                    if dropped:
                        reasons = tuple(f"field_{name}" for name in dropped)
                        yield Blocked(reasons, header.model)
                    output = event.output.model_copy(
                        update={"say": " ".join(filter(None, said)), "fields_filled": kept}
                    )
                    yield Finished(
                        output,
                        event.model,
                        event.first_token_ms,
                        event.total_ms,
                        event.input_tokens,
                        event.cached_tokens,
                        event.output_tokens,
                    )
                case Failed():
                    if said:
                        yield event
                    else:
                        yield Blocked((f"failed_{event.reason}",), header.model if header else "")
                    return
                case Waiting():
                    yield event


def _spoken(turn: TurnInput, say: str, handoff: str | None) -> list[TurnEvent]:
    """Un turno que decide la guardia: sin acción y sin datos nuevos."""
    output = TurnOutput.model_validate(
        {
            "confidence": 1,
            "handoff_request": handoff,
            "action": None,
            "say": say,
            "fields_filled": [],
            "next_step": turn.manual_step,
        }
    )
    events: list[TurnEvent] = [Header(1, output.handoff_request, None, GUARD)]
    if say:
        events.append(Sentence(say))
    return [*events, Finished(output, GUARD, 0, 0, 0, 0, 0)]


def _note(blocked: Blocked) -> str:
    """Qué corregir. El texto anterior ayuda a no repetir el mismo error."""
    why = "; ".join(WHY[reason] for reason in blocked.reasons if reason in WHY)
    if not why:
        return ""
    before = (
        f"Tu respuesta anterior, “{blocked.text}”, no sonó"
        if blocked.text
        else ("Tu respuesta anterior no se usó")
    )
    return f"{before}: {why}. Escribe otra que cumpla las reglas y responda a la persona."
