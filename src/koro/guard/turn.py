"""El turno completo con sus filtros. Es lo que usa el director en lugar del motor."""

import asyncio
from collections.abc import AsyncGenerator, Sequence
from contextlib import aclosing
from dataclasses import dataclass, field, replace

from koro.contracts import FieldUpdate, TurnInput, TurnOutput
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
from koro.understanding import Heard, NoteTaker, Reader

from .fallback import emergency, fallback, offer
from .gloss import Glosser, needs_gloss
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
    "rounded": "recortaste un monto: dilo completo, con los centavos",
    "misread": "leíste mal el número de la orden o del reporte: una letra y sus cuatro cifras",
    "unit": "nombraste una unidad que no es la de esta persona",
    "address": "diste una dirección que no está en `resultados`",
    "name": "diste un nombre propio que no está en los datos",
    "technician_on_way": "dijiste que el técnico aceptó o va en camino y no está comprobado",
    "technician_called": "dijiste que llamaste al técnico y no se le ha llamado",
    "order_created": "dijiste que la orden ya está creada y no está comprobado",
    "visit_booked": "dijiste que la visita ya está reservada y no está comprobado",
    "assignment_saved": "dijiste que ya quedó registrado y no está comprobado",
    "visit_cancelled": "dijiste que la visita quedó cancelada o cambiada; eso lo hace una persona",
    "wrong_order": "esa acción todavía no toca: va primero la primera de `acciones_que_faltan`",
    "not_for_this_case": "en esta situación no va nadie: solo queda el registro. No digas que "
    "va una cuadrilla ni un técnico",
    "other_channel": "mandaste a la persona a una página, una app o un número que no existen",
    "wrong_self": "te presentaste con el nombre de otro especialista",
    "attempts": "dijiste cuántos intentos quedan: no lo digas, solo pide el PIN otra vez",
    "nothing_to_notify": "no hay nada nuevo que mandar por mensaje: di los datos en voz alta",
    "unconfirmed": "no pidas todavía esa acción: falta un dato, o la persona no ha dicho que sí. "
    "Pregunta lo que falta, o lee los datos en una sola pregunta de sí o no",
    "not_assigned": "dijiste que falta asignarlo, y no lo sabes: di solo que está recibido",
    "order_changed": "dijiste que cambiaste la orden, y no se puede: eso lo hace una persona",
    "sms_promised": "prometiste un mensaje sin proponer `enviar_sms` en `action`",
    "sms_sent": "dijiste que ya enviaste el mensaje y no está comprobado",
    "sms_delivered": "dijiste que el mensaje llegó y no está comprobado",
    "location_known": "dijiste que ya tienes la ubicación y todavía no llegó",
    "pin_verified": "dijiste que la persona quedó verificada y no lo está",
    "all_done": "dijiste que ya está listo y no está comprobado",
    "handoff": "dijiste que pasas la llamada sin pedirlo en `handoff_request`",
    "doing_now": "dijiste que lo haces ahora sin proponerlo en `action`",
    "service_back": "dijiste cuándo vuelve el servicio, o que ya se sabe o se trabaja en el "
    "corte, y no lo sabes",
    "work_started": "dijiste que ya se trabaja en eso, y solo se sabe que está asignado",
    "area": "dijiste que falla en toda la zona, y la persona solo habló de su casa",
    "bill_cause": "explicaste por qué subió la factura o qué la va a arreglar: no lo sabes",
    "someone_today": "dijiste que alguien puede atender o resolver hoy, y no lo sabes",
    "no_cut": "prometiste que no habrá corte, y eso no lo sabes",
    "payment_done": "dijiste que entró un pago, y no puedes recibirlos ni verlos",
    "cost_promise": "prometiste algo sobre el costo",
    "says_it_is_safe": "no ves el lugar: no digas que es seguro ni que puede volver a entrar",
    "confirms_customer": "confirmaste que alguien es cliente o socio, o que su cuenta está activa",
    "claims_human": "dijiste o diste a entender que eres una persona",
    "asks_pin_aloud": "pediste el PIN en voz alta; se marca en el teclado",
    "internal_id": "leíste un identificador interno",
    "currency": "dijiste otra moneda: todos los montos son en dólares",
    "next_person": "no digas qué hará o sabrá la persona que sigue: solo que pasas la llamada",
    "unread": "no se pudo revisar esa frase: dilo más corto y simple",
    "language": "respondiste en otro idioma",
    "link": "leíste un enlace o un correo",
    "too_long": "la respuesta es demasiado larga para oírla",
    "action_repeated": "propusiste una acción que ya se hizo, sigue en curso o ya falló",
    "needs_person": "ya no puedes resolverlo: dilo y pide el traspaso a `human`",
    "handoff_before_pin": "pediste el traspaso antes de verificar el PIN; sigue con tu paso",
    "handoff_wrong_role": "pediste el traspaso a quien no es; le toca a quien dice `le_toca_a`",
    "bad_args": "los argumentos de la acción no son válidos",
    "number_not_said": "la persona no ha dicho ese número de reporte: pídeselo o, si no lo tiene, "
    "ofrece una persona",
    "low_confidence": "no estabas seguro de haber entendido; si hace falta, pregunta",
}


@dataclass(frozen=True)
class Blocked:
    """Para la traza. `text` no sonó y puede traer datos personales: no se publica."""

    reasons: tuple[str, ...]
    model: str
    text: str = field(repr=False, default="")


type GuardedEvent = TurnEvent | Blocked | Heard
"""`Heard` llega antes de que suene algo. Si trae `danger`, el director activa ese protocolo."""


class GuardedTurns:
    """Uno por paquete, junto al motor."""

    def __init__(
        self,
        engine: SpecialistEngine,
        guard: Guard,
        retries: Sequence[Tier] = ("fast", "capable"),
        reader: Reader | None = None,
        notes: NoteTaker | None = None,
        gloss: Glosser | None = None,
    ) -> None:
        if guard.unread and gloss is None:
            raise ValueError(f"falta Glosser: la guardia no lee {', '.join(guard.unread)}")
        self._engine = engine
        self._guard = guard
        self._reader = reader
        self._notes = notes
        self._gloss = gloss
        self._retries = retries

    def listen(self, turn: TurnInput) -> asyncio.Task[Heard | None] | None:
        """La segunda lectura de lo que se acaba de oír. Se puede empezar antes del turno."""
        last = turn.recent_turns[-1] if turn.recent_turns else None
        if self._reader is None or last is None or last.speaker != "caller":
            return None
        if turn.specialist in ("safety", "technician_outbound"):
            return None
        turn = masked(turn)
        return asyncio.create_task(self._reader.read(turn, self._guard.danger(turn)))

    async def turn(
        self,
        turn: TurnInput,
        first: AsyncGenerator[TurnEvent] | None = None,
        reading: asyncio.Task[Heard | None] | None = None,
    ) -> AsyncGenerator[GuardedEvent]:
        """`first` es el turno adelantado, `EarlyTurn.confirm(masked(turn))`, si lo hay.
        `reading`, lo que devolvió `listen` si se llamó antes.

        Termina con Finished, y su `say` es lo que sonó. Solo termina con Failed si el modelo
        se cortó cuando ya sonaba algo.
        """
        turn = masked(turn)
        reading = reading or self.listen(turn)
        notes = asyncio.create_task(self._notes.take(turn)) if self._notes else None
        try:
            if suspected := self._guard.danger(turn):
                heard = await reading if reading else None
                # Solo se descarta si la segunda lectura contestó y dice que no hay peligro.
                if heard is None or heard.danger:
                    if first:
                        await first.aclose()
                    for event in _protocol(turn, heard or Heard(None, None, suspected[0])):
                        yield event
                    return
            async with aclosing(self._filtered(turn, first)) as events:
                async for event in events:
                    if reading and not isinstance(event, Waiting | Blocked):
                        # Nada suena ni se ejecuta antes de saber si hay peligro.
                        heard, reading = await reading, None
                        if heard and heard.danger:
                            for spoken in _protocol(turn, heard):
                                yield spoken
                            return
                        if heard:
                            yield heard
                    if notes and isinstance(event, Finished):
                        # Ya sonó todo: esperar aquí no demora la voz.
                        event = self._completed(turn, event, await notes)
                    yield event
        finally:
            for task in (reading, notes):
                if task:
                    task.cancel()

    def _completed(self, turn: TurnInput, event: Finished, found: list[FieldUpdate]) -> Finished:
        """Suma lo que el especialista dejó sin anotar. Lo suyo manda."""
        noted = {item.name for item in event.output.fields_filled}
        more = [item for item in found if item.name not in noted]
        if not more:
            return event
        header = Header(1, None, None, event.model)
        output = event.output.model_copy(update={"fields_filled": more})
        kept, _ = self._guard.review(turn, header, self._engine.local_time()).fields(output)
        filled = [*event.output.fields_filled, *kept]
        return replace(event, output=event.output.model_copy(update={"fields_filled": filled}))

    async def _filtered(
        self, turn: TurnInput, first: AsyncGenerator[TurnEvent] | None
    ) -> AsyncGenerator[TurnEvent | Blocked]:
        clock = asyncio.get_running_loop().time
        start = clock()
        waited = False
        blocked = Blocked((), "")
        both = None
        if self._gloss and needs_gloss(turn.case.language):
            # Empieza a la vez que el modelo escribe: cuando llegue la primera frase, ya está.
            both = asyncio.create_task(self._gloss.turn(turn, self._guard.staff))
        source = first or self._engine.turn(turn)
        for tier in (*self._retries, None):
            attempt = self._attempt(turn, source, both)
            async with aclosing(source), aclosing(attempt) as checked:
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
        self,
        turn: TurnInput,
        events: AsyncGenerator[TurnEvent],
        both: asyncio.Task[TurnInput] | None,
    ) -> AsyncGenerator[TurnEvent | Blocked]:
        """Un intento. Si nada suyo sonó, termina con Blocked y se puede probar otra vez."""
        review: Review | None = None
        header: Header | None = None
        said: list[str] = []
        async for event in events:
            match event:
                case Header():
                    # Un peligro no espera a la traducción: su frase ya está revisada.
                    danger = event.handoff_request == "safety"
                    known = await both if both and not danger else None
                    review = self._guard.review(turn, event, self._engine.local_time(), known)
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
                    english = None
                    if self._gloss and both:
                        english = await self._gloss.english(
                            event.text, (*self._guard.staff, *review.places)
                        )
                    verdict = review.sentence(event.text, english)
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
                            said.append(offer(turn, english or event.text))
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


def _protocol(turn: TurnInput, heard: Heard) -> list[GuardedEvent]:
    """La frase aprobada la dice el protocolo de seguridad, no un modelo."""
    return [heard, *_spoken(turn, "", "safety")]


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
