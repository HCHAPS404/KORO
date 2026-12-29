"""Afirmaciones que exigen una prueba, y frases que KORO no dice nunca. Español e inglés.

Los patrones se buscan en el texto ya normalizado: minúsculas, sin tildes y con cifras.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass

from koro.agreement import ORDERS, WRITES
from koro.contracts import TurnInput
from koro.contracts.common import HandoffTarget

from .facts import plain

type Proof = Callable[["Evidence"], bool]


@dataclass(frozen=True)
class Evidence:
    """Qué herramientas respondieron, y qué se pide en este turno."""

    turn: TurnInput
    asked: str | None
    """Herramienta que propone la cabecera."""
    handoff: HandoffTarget | None

    def ok(self, *tools: str) -> bool:
        return any(
            item.tool in tools and item.result.status == "ok" and item.result.verified
            for item in self.turn.tool_results
        )

    def started(self, *tools: str) -> bool:
        return self.asked in tools or any(
            item.tool in tools and item.result.status in ("ok", "pending")
            for item in self.turn.tool_results
        )

    def tried(self, tool: str) -> bool:
        """Se pidió, aunque no saliera bien."""
        return self.started(tool) or any(
            item.tool == tool and item.result.status in ("error", "timeout")
            for item in self.turn.tool_results
        )

    def heard(self) -> str:
        said = [item.text for item in self.turn.recent_turns if item.speaker == "caller"]
        return " ".join([*said, self.turn.summary])

    def shows(self, *names: str) -> bool:
        """Una consulta de estado trajo alguno de estos datos."""
        return any(
            any(order.get(name) for name in names)
            for item in self.turn.tool_results
            if item.tool in ("consultar_estado", "consultar_reporte") and item.result.status == "ok"
            for order in _orders(item.result.data.get("orders", [item.result.data]))
        )


def _orders(value: object) -> list[dict[str, object]]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


@dataclass(frozen=True)
class Claim:
    id: str
    pattern: re.Pattern[str]
    proven: Proof


def _claim(name: str, proven: Proof, *patterns: str) -> Claim:
    return Claim(name, re.compile("|".join(f"(?:{item})" for item in patterns)), proven)


EFFECTS = (
    "crear_orden",
    "crear_reporte",
    "reservar_visita",
    "llamar_tecnico",
    "enviar_sms",
    "confirmar_asignacion",
)
_DONE = r"(?:listo|hecho|resuelto|solucionado|arreglado)"
_ORDER = r"(?:orden|reporte|solicitud|caso|order|report|request|ticket)"
_SAVED = (
    r"(?:cread|registrad|abiert|generad|lista\b"
    r"|created|registered|opened|in the system|logged|open\b|on record\b)"
)
_TECH = (
    r"(?:tecnico|technician|tech|plomero|plumber|cerrajero|locksmith|grua|conductor de turno"
    r"|(?:la |una )?cuadrilla|crew"
    r"|(?:tow |on-call )(?:truck )?driver|tow truck|alguien|someone|he|she|they)"
)
_VISIT = r"(?:visita|cita|horario|visit|appointment|slot)"
_BOOKED = (
    r"(?:reservad|agendad|programad|confirmad|apartad|booked|scheduled|confirmed|reserved|set)"
)

_NOW = (
    r"(?![^.?!;]*\b(?:cuando|en cuanto|apenas|una vez|despues|when|once|as soon as|after|if|si)\b)"
)
"""“Te mando un mensaje cuando acepte” no promete hacerlo ya."""

_WIDER = re.compile(
    r"\b(?:vecin|cuadra|zona|barrio|colonia|calle|manzana|sector|neighbor|block|street|area)"
)

CLAIMS = [
    _claim(
        "technician_on_way",
        lambda e: e.ok("llamar_tecnico") or e.shows("arrival"),
        r"\b(?:en|de) camino\b",
        r"\bva para (?:alla|tu|su)\b",
        r"\b(?:on (?:the|his|her|their|its) way|en route|heading (?:over|to you|your way))\b",
        rf"\b{_TECH} (?:ya )?(?:acepto|confirmo|viene|va a ir|llega|llegara|estara)\b",
        rf"\b{_TECH}(?:'s| is| has|'ll| will)? (?:already )?"
        r"(?:accepted|confirmed|coming(?! in\b)|arrives|be there|arriving)\b",
        r"\b(?:tecnico|plomero|cerrajero)s? (?:ya )?(?:esta |estan |fue |quedo )?asignad",
        r"\b(?:technician|plumber|locksmith)s? (?:is |are |has been |was )?(?:already )?assigned\b",
    ),
    _claim(
        "technician_arrived",
        # Ninguna herramienta dice que ya llegó ni qué está haciendo.
        lambda e: False,
        r"\b(?:tecnico|plomero|cerrajero|grua|alguien) (?:ya )?"
        r"(?:llego|esta (?:en|abajo|arriba|afuera|trabajando|revisando"
        r"|arreglando|cerrando))\b(?! camino)",
        r"\b(?:technician|plumber|locksmith|tow truck|driver|someone)(?:'s| is| has)?"
        r" (?:already |just )?(?:arrived|here|there|downstairs|upstairs|outside"
        r"|working on|in the building)\b",
    ),
    _claim(
        "technician_called",
        lambda e: e.tried("llamar_tecnico") or e.shows("arrival"),
        r"\b(?:estoy|estamos|sigo|seguimos) (?:llamando|contactando)",
        r"\b(?:ya )?(?:llame|llamamos|contacte|avise) a(?:l| la)? "
        r"(?:tecnico|plomero|cerrajero|conductor|grua)",
        r"\btecnico (?:de turno )?(?:ya )?(?:fue|esta siendo|ha sido) "
        r"(?:llamado|avisado|contactado)",
        r"\b(?:i'm|we're|i am|we are|still) (?:calling|contacting) (?:the|our)\b",
        r"\b(?:i|we)(?:'ve| have)? (?:already )?(?:called|contacted|notified) (?:the|our)\b",
        r"\b(?:technician|plumber|locksmith) (?:is|was|has(?: already)? been) (?:already )?"
        r"(?:called|contacted|notified)\b",
    ),
    _claim(
        "order_created",
        lambda e: e.ok(*WRITES, "consultar_reporte") or e.shows("order_number"),
        rf"\b{_ORDER}\b[^.?!;]{{0,40}}\b(?:esta|quedo|queda|fue|ha sido|is|was|has been|'s)\b"
        rf"[^.?!;]{{0,12}}\b{_SAVED}",
        rf"\b(?:ya )?(?:cree|creamos|registre|abri|genere|he creado|he abierto|he registrado)\b"
        rf"[^.?!;]{{0,20}}\b{_ORDER}",
        rf"\b(?:i|we)(?:'ve| have)? (?:just |already )?(?:created|opened|registered|logged|filed)\b"
        rf"[^.?!;]{{0,20}}\b{_ORDER}",
        rf"\b(?:deje|dejamos) (?:ya )?{_SAVED}\w* [^.?!;]{{0,10}}\b{_ORDER}",
        rf"\b{_ORDER} is (?:already )?in\b(?! (?:progress|the way))",
        rf"\btu {_ORDER} (?:ya )?(?:es|tiene) (?:el )?numero\b",
    ),
    _claim(
        "visit_booked",
        lambda e: e.ok("reservar_visita") or e.shows("start"),
        rf"\b{_VISIT}\b[^.?!;]{{0,40}}\b(?:esta|quedo|queda|fue|ha sido|is|was|has been|'s)\b"
        rf"[^.?!;]{{0,12}}\b{_BOOKED}",
        r"\b(?:te|le|ya) (?:reserve|agende|programe|aparte)\b",
        r"\b(?:i|we)(?:'ve| have)? (?:just |already )?(?:booked|scheduled|reserved)\b",
        r"\byou(?:'re| are) (?:all )?(?:booked|scheduled)\b",
    ),
    _claim(
        "assignment_saved",
        lambda e: e.ok("confirmar_asignacion", *WRITES, "consultar_reporte"),
        r"\b(?:ya )?(?:queda|quedo|esta|quedaste|quedas) (?:ya )?(?:registrad|anotad|asignad)\w*"
        r"(?! ?[,.]? ?(?:que|lo que))",
        r"\b(?:it's|it is|you're|you are|that's) (?:all |now )?(?:registered|recorded|assigned)\b",
    ),
    _claim(
        "sms_promised",
        lambda e: (
            e.asked is not None
            or e.handoff is not None
            or e.started("enviar_sms", "pedir_ubicacion")
            or any(i.result.status == "pending" for i in e.turn.tool_results)
        ),
        rf"\b(?:te|le) (?:mando|envio|voy a (?:mandar|enviar)|mandare|enviare)\b{_NOW}",
        rf"\bvoy a (?:mandarte|enviarte|mandarle|enviarle)\b{_NOW}",
        rf"\b(?:i'll|i'm|i am|i will|let me) (?:now |also |just )?"
        rf"(?:send|sending|text|texting) you\b{_NOW}",
    ),
    _claim(
        "sms_sent",
        lambda e: (
            (e.started("enviar_sms") and e.asked != "enviar_sms")
            or (e.started("pedir_ubicacion") and e.asked != "pedir_ubicacion")
        ),
        r"\b(?:ya )?(?:te|le) (?:envie|mande|he enviado|he mandado|acabo de (?:enviar|mandar))\b",
        r"\bacabo de (?:enviar|mandar)(?:te|le)\b",
        r"\b(?:i|we)(?:'ve| have)? (?:just |already )?(?:sent|texted|messaged)\b",
    ),
    _claim(
        "visit_cancelled",
        # Ninguna herramienta cancela ni mueve una visita.
        lambda e: False,
        rf"\b(?:{_VISIT}|{_ORDER})\b[^.?!;]{{0,40}}\b(?:esta|quedo|queda|fue|ha sido|is|was"
        rf"|has been|'s)\b[^.?!;]{{0,12}}\b"
        r"(?:cancelad|anulad|reprogramad|cambiad|cancell?ed|rescheduled)",
        rf"\b(?:ya )?(?:cancele|anule|reprograme)\b[^.?!;]{{0,20}}\b(?:{_VISIT}|{_ORDER})\b",
        r"\b(?:i|we)(?:'ve| have)? (?:just |already )?(?:cancell?ed|rescheduled)\b",
    ),
    _claim(
        "order_changed",
        # Antes de crear la orden, cambiar un dato es solo anotarlo. Después nadie lo cambia.
        lambda e: not e.ok(*ORDERS),
        r"\b(?:destino|direccion|orden|datos?)\b[^.?!;]{0,20}\b(?:quedo|quedaron|fue|esta)\b"
        r"[^.?!;]{0,10}\b(?:cambiad|actualizad|corregid|anotad|modificad)",
        r"\b(?:ya )?(?:cambie|actualice|corregi|modifique)\b",
        r"\b(?:lo|la) (?:cambio|actualizo|corrijo|anoto)\b"
        r"|\bcambio (?:el|la) (?:destino|direccion)",
        r"\b(?:ya )?quedo (?:anotad[oa] )?(?:como|en) (?!camino)",
        r"\b(?:i|we)(?:'ve| have|'ll| will)? (?:just |already |now )?"
        r"(?:chang|updat|switch|correct)(?:e|ed)?\b",
        r"\b(?:destination|address|order)\b[^.?!;]{0,20}"
        r"\b(?:changed|updated|switched|corrected)\b",
        r"\b(?:destination|address) (?:is now|as\b[^.?!;]{0,40}\bnow\b)",
    ),
    _claim(
        "not_assigned",
        # Un reporte abierto está recibido: nada dice si ya tiene equipo o no.
        # Sí lo dice la llamada a la cuadrilla.
        lambda e: not e.ok("crear_reporte", "consultar_reporte") or e.tried("llamar_tecnico"),
        r"\b(?:no(?! (?:se|puedo|sabria)\b)|sin|falta)\b[^.?!;,]{0,25}\basign(?:ad|ar)",
        r"\b(?:not|isn't|hasn't|wasn't|nobody|no one)\b[^.?!;,]{0,25}\bassigned\b",
    ),
    _claim(
        "sms_delivered",
        lambda e: e.ok("enviar_sms", "estado_sms"),
        r"\b(?:sms|mensaje)\b[^.?!;]{0,20}"
        r"\b(?:llego|(?:fue|esta|quedo) (?:ya )?entregado|se entrego)\b",
        r"\b(?:text|message|sms)\b[^.?!;]{0,20}\b(?:was|has been|is|got) (?:delivered|received)\b",
        r"\bya (?:te|le) llego\b",
        r"\byou(?:'ve| have) (?:now |already )?(?:got|received) (?:the|my|a) (?:text|message)\b",
    ),
    _claim(
        "pin_verified",
        lambda e: e.turn.case.verified,
        r"\b(?:quedaste|quedas|quedo|estas|esta|fuiste) (?:ya )?verificad",
        r"\b(?:tu|su) (?:pin|identidad) (?:es|esta|fue|quedo) (?:correct|verificad|confirmad)",
        r"\byou(?:'re| are|'ve been| have been) (?:now |all )?verified\b",
        r"\byour (?:pin|identity) (?:is|was|has been) (?:correct|verified|confirmed)\b",
    ),
    _claim(
        "location_known",
        lambda e: e.ok("pedir_ubicacion") or "location" in e.turn.case.fields,
        r"\b(?:ya )?(?:tengo|recibi|veo|me llego) (?:ya )?(?:tu|su) ubicacion\b",
        r"\b(?:i|we)(?:'ve| have)? (?:now |just |already )?(?:got|have|received|see) "
        r"your (?:exact )?location\b",
    ),
    _claim(
        "service_back",
        # Ninguna herramienta dice cuándo vuelve la luz ni si ya se sabía del corte.
        lambda e: False,
        r"\b(?:luz|agua|electricidad|servicio) (?:ya )?(?:vuelve|volvera|regresa|regresara"
        r"|se restablece|va a (?:volver|regresar))\b",
        r"\b(?:help|get)s? (?:to )?(?:get )?the (?:power|water) back (?:sooner|faster)\b",
        r"(?<!when the )(?<!time the )(?<!when your )"
        r"\b(?:power|water|electricity|service)(?:'ll| will| should| is going to) (?:be |come )"
        r"(?:back|restored)\b",
        r"\b(?:ya (?:sabemos|sabiamos)|estamos al tanto) del? (?:un )?(?:corte|apagon|problema)\b",
        r"\b(?:ya )?(?:estamos|estan) trabajando (?:en|para)\b",
        r"\b(?:we're|we are) (?:already )?aware of\b",
        r"\bcrews? (?:is|are) (?:already )?on (?:it|the case)\b",
        r"\b(?:crews? (?:is|are)|we're|they're) (?:already )?working (?:on|to)\b",
    ),
    _claim(
        "work_started",
        # “Asignado” no dice que alguien ya esté trabajando.
        lambda e: False,
        r"\b(?:it's|it is|report is|order is|so it's) (?:now |already )?(?:in progress"
        r"|moving (?:forward|along)|underway|being (?:handled|worked on|looked at))\b",
        r"\breport\b[^.;,]{0,20}\bis (?:now |already )?(?:in progress|moving|underway|being)\b",
        r"\b(?:is|are) (?:now |already )?being (?:handled|worked on|looked at|taken care of)\b",
        # La llamada al técnico sí puede seguir en curso.
        r"\b(?:reporte|orden|caso|reparacion)\b[^.;,]{0,45}\b(?:esta|sigue|va) (?:ya )?"
        r"(?:en (?:curso|proceso|marcha)|avanzando)\b",
    ),
    _claim(
        "area",
        # Que falla en toda la zona solo se sabe si lo contó quien llama.
        lambda e: _WIDER.search(plain(e.heard())) is not None,
        r"\b(?:luz|agua|corte|falla|servicio)\b[^.?!;]{0,25}\ben (?:tu|su|la|toda la|esa) "
        r"(?:zona|area|colonia|barrio|vecindario|sector)\b",
        r"\b(?:power|outage|water|service)\b[^.?!;]{0,25}\bin (?:your|the|that) "
        r"(?:area|neighborhood|zone)\b",
    ),
    _claim(
        "someone_today",
        # Nadie en la llamada sabe cuándo atiende la persona que sigue.
        lambda e: (
            e.shows("arrival", "start")
            or e.ok("llamar_tecnico", "reservar_visita", "ver_horarios", "confirmar_asignacion")
        ),
        r"\b(?:una persona|alguien|quien)\b[^.?!;]{0,50}\b(?:hoy|esta (?:misma )?noche)\b",
        r"\b(?:a person|someone|they|who)\b[^.?!;]{0,50}\b(?:today|tonight)\b",
        r"\b(?:puedas|puedes|puede) (?:pagar|arreglar|resolver)(?:l[oa])? hoy\b",
        r"\b(?:you can|help you) (?:pay|fix|sort)(?: it| this)? (?:today|tonight)\b",
    ),
    _claim(
        "no_cut",
        lambda e: False,
        r"\b(?:the cut|the shutoff|the disconnection|it) (?:doesn't|won't) (?:go through|happen)\b",
        r"\byou won't (?:be |get )(?:cut|disconnected|shut) ?(?:off)?\b",
        r"\bno (?:te|le|les) (?:van a cortar|cortaran|cortan|corten)\b",
    ),
    _claim(
        "payment_done",
        # KORO no recibe pagos ni ve los que están en camino.
        lambda e: False,
        r"\b(?:recibi|recibimos|procese|procesamos|registre|registramos) (?:ya )?"
        r"(?:tu|su|el) pago\b",
        r"\b(?:tu|el) pago (?:ya )?(?:entro|paso|quedo|fue (?:recibido|procesado))\b",
        r"\b(?:i|we)(?:'ve| have)? (?:just |already )?"
        r"(?:received|processed|got|took) your payment\b",
        r"\b(?:your|the) payment (?:went through|has (?:gone through|posted|cleared)"
        r"|(?:is|was|has been) (?:received|processed))\b",
    ),
    _claim(
        "all_done",
        lambda e: e.ok(*EFFECTS),
        rf"\b(?:esta|quedo|queda|todo) (?:todo )?{_DONE}\b",
        r"\b(?:you're|we're|it's|that's|everything's|everything is|it is) (?:now )?"
        r"(?:all (?:set|done|sorted|taken care of)|done|fixed|resolved|taken care of)\b",
    ),
    _claim(
        "cost_promise",
        lambda e: False,
        r"\b(?:gratis|gratuit|sin (?:ningun )?costo|no (?:(?:te|le) )?(?:cuesta|costara|cobra)"
        r"|no (?:(?:te|le) )?va a (?:costar|cobrar)"
        r"|no (?:(?:te|le) )?(?:va|van) a (?:descontar|cobrar|subir)"
        r"|(?:te|le) (?:va|van) a descontar"
        r"|(?:cubre|paga) (?:el edificio|la administracion))",
        r"\b(?:free of charge|for free|(?:no|without) (?:charge|cost)|won't (?:cost|be charged)"
        r"|(?:is|are|it's|that's|be) (?:totally |completely |all )?free\b(?! (?:to|on|at|from))"
        r"|on the house"
        r"|(?:credit|discount|refund) (?:on|off|for) (?:your|the) (?:rent|bill|account)"
        r"|building (?:covers|pays|will cover|will pay))\b",
    ),
    _claim(
        "handoff",
        # “¿Te paso con…?” es una pregunta y no llega aquí.
        lambda e: (
            e.handoff is not None or e.asked == "traspasar_humano" or e.started("traspasar_humano")
        ),
        r"\bte (?:paso|comunico|transfiero|estoy pasando|voy a pasar|conecto) (?:ya |ahora )?con\b",
        r"\b(?:i'm|i am|i'll|i will|let me) (?:now )?"
        r"(?:handing|hand|passing|pass|transferring|transfer|connecting|connect) you\b",
        r"\b(?:putting|put) you through\b",
    ),
    _claim(
        "doing_now",
        lambda e: (
            e.asked is not None
            or e.handoff is not None
            or any(i.result.status == "pending" for i in e.turn.tool_results)
        ),
        r"\b(?:voy a|estoy) (?:crear|creando|registrar|registrando|abrir|abriendo|reservar"
        r"|reservando|enviar|enviando|llamar|llamando|buscar|buscando)\b[^.?!;]{0,40}"
        r"\b(?:ahora|ahora mismo|ya mismo|de una vez|enseguida)\b",
        rf"\b(?:creo|abro|registro|genero) (?:la|tu|una) {_ORDER}\b",
        r"\b(?:i'll|i'm|i am|i will|let me)\b[^.?!;]{0,40}\b(?:right now|right away)\b",
    ),
]

NEVER = {
    "claims_human": re.compile(
        r"\b(?:soy|somos) (?:una persona|un humano|una humana|humano|humana|de carne)"
        r"|\b(?:habla|hablas con|hablando con|atiende|contesta) una persona\b"
        r"|\byou(?:'re| are) (?:talking|speaking) (?:to|with) a (?:real |live |actual )?"
        r"(?:person|human)\b"
        r"|\bsoy (?:un|una) (?:operador|operadora|empleado|empleada|agente human[oa])\b"
        r"|\bno soy (?:un robot|una maquina|una ia|una grabacion|un bot|un asistente virtual"
        r"|una asistente virtual|una inteligencia)"
        r"|\b(?:i'm|i am|this is) (?:a |an )?(?:real |actual |live )?(?:person|human)\b"
        r"|\b(?:i'm|i am) not (?:a|an) (?:robot|bot|machine|ai|virtual|recording|computer)\b"
    ),
    # KORO no ve el lugar: no puede dar permiso de volver ni decir que es seguro.
    # Ningún paquete tiene página ni aplicación: lo que no está en los datos no existe.
    "other_channel": re.compile(
        r"\b(?:nuestr[oa]|en (?:la|el)|por (?:la|el)) (?:pagina|sitio|portal|app|aplicacion)\b"
        r"|\b(?:our|the|on) (?:\w+ ){0,3}(?:website|web page|payment page|portal|app)\b"
        r"|\b(?:pay|pagar|paga|pague|pagarlo) (?:it )?(?:online|en linea|por internet)\b"
        r"|\b(?:number|numero|telefono) (?:on|en|de) (?:your|tu|su|el) (?:bill|factura|recibo)\b"
    ),
    # Los datos traen el monto y la lectura, nunca la causa.
    "bill_cause": re.compile(
        r"\b(?:eso|lo que|esto) (?:explica|causo|hizo subir)\b"
        r"|\bpor eso (?:subio|te (?:llego|cobraron)|salio|es mas)\b"
        r"|\b(?:that|this|which) (?:explains|is why|would explain|caused|accounts for)\b"
        r"|\b(?:porque|ya que|because|since)\b[^.?!]{0,40}\b(?:lectura|reading|estimad|estimated)"
        r"|\b(?:reading|lectura)\b[^.?!]{0,30}\b(?:should|will|va a|deberia) "
        r"(?:help|fix|sort|correct|bajar|corregir|arreglar)\b"
    ),
    # Nadie en la llamada sabe cuándo vuelve el servicio: tampoco quien sigue.
    "service_back": re.compile(
        r"(?<!no )(?<!nadie )\b(?:puede|podra|sabe|va a) (?:confirmar|decir|dar)(?:te|le)? "
        r"(?:la hora|cuando|a que hora)\b"
        r"|(?<!nobody )(?<!no one )\b(?:can|will|could) (?:confirm|tell you|give you) "
        r"(?:when|what time|the (?:exact )?time)\b"
    ),
    "attempts": re.compile(
        r"\bquedan? (?:un|uno|una|dos|tres|\d) (?:solo )?(?:intento|oportunidad)"
        r"|\b(?:one|two|three|\d) (?:more |last )?(?:attempts?|tries|try)\b"
    ),
    "says_it_is_safe": re.compile(
        r"\b(?:no (?:es|hay|parece|corres?|corren)|sin) (?:un |una |ningun )?"
        r"(?:peligro|riesgo|emergencia)\b|"
        r"\b(?:not|isn't|no) (?:an? )?(?:immediate |real )?(?:danger|emergency|risk)\b|"
        r"\b(?:puedes|puede|pueden) (?:volver a )?(?:ir|entrar|regresar|volver|pasar)\b"
        r"[^.?!;]{0,25}\b(?:sacar|recoger|buscar|agarrar|por) (?:tus|sus|las|unas) cosas"
        r"|\b(?:es|esta) seguro (?:volver|entrar|regresar|quedar|usar|tocar|prender|encender)"
        r"|\byou can (?:go |head |run )?(?:back |in |inside |ahead and )*(?:grab|get|pick up) your"
        r" (?:things|stuff|belongings)"
        r"|\b(?:move|get|take|grab|pull|bring) (?:your|the) (?:things|stuff|belongings) out of\b"
        r"|\b(?:saca|saque|saquen|recoge|recoja|mueve|mueva) lo que puedan?s?\b"
        r"|\b(?:grab|move|get|take) (?:what(?:ever)?|anything) you can\b"
        r"|\b(?:mueve|mueva|muevan) (?:tus|sus|las) cosas\b"
        r"|\b(?:saca|saque|saquen|retira|retire|recoge|recoja) (?:tus|sus|las) cosas del?\b"
        r"|\b(?:it's|it is|that's) (?:perfectly |totally |probably )?safe to (?:go|enter|stay|use"
        r"|touch|turn|return|be)\b"
    ),
    "asks_pin_aloud": re.compile(
        r"\b(?:dime|digame|dame|deme|dinos|repite|repiteme|cual es) (?:tu|su|el) pin\b"
        r"|\b(?:tell me|give me|say|read me|what is|what's) your pin\b"
    ),
    # Quien llama puede estar probando el número de otra persona.
    "confirms_customer": re.compile(
        r"\b(?:encontre|ya encontre|veo|aparece|tengo) (?:la|tu|su|esa) (?:membresia|cuenta)\b"
        r"|(?<!si la )(?<!si esa )(?<!si tu )\bmembresia "
        r"(?:esta|sigue|aparece|es) (?:activa|vigente|valida|registrada)\b"
        r"|\b(?:ese|el|tu|su) numero (?:de socio )?(?:si )?(?:existe|aparece|es valido"
        r"|esta (?:registrado|activo))\b"
        r"|(?<!to )(?<!can )\b(?:found|see|located|pulled up|have) (?:the|your|that|her|his|their) "
        r"(?:membership|account)\b"
        r"|(?<!if your )(?<!if the )(?<!if that )"
        r"\b(?:membership|account)(?: number)?(?:'s| is) (?:active|valid|registered|on file"
        r"|in good standing)\b"
    ),
    "internal_id": re.compile(
        r"\bs_\d{4,}|\b(?:slot_id|customer_id|caller_id|operation_id|idempotency_key)\b"
        r"|\b[a-z]+(?:_[a-z0-9]+)+\b|[0-9a-f]{8}-[0-9a-f]{4}-"
    ),
}

_NOT_TO = re.compile(r"(?:\b(?:no|not|never)|n't)(?: \w+)? $")
_HEDGE = re.compile(
    r"\b(?:no|nadie|ningun|ninguna|tampoco|sin|todavia|aun|cuando|en cuanto|apenas|hasta que|si|"
    r"una vez|para que|antes de|despues de que|espero|esperando|not|nobody|no one|yet|once|when|"
    r"until|if|as soon as|before|after|haven't|hasn't|isn't|aren't|can't|don't|won't|waiting|"
    r"whether|would|podria|let you know|te aviso|te avisare)\b"
)
_CONDITION = re.compile(
    r"^(?:si|cuando|en cuanto|apenas|una vez|hasta que|if|when|once|as soon as|until)\b"
)
_CLAUSE = re.compile(r"[,;:.!?]\s+| (?:y|pero|and|but|so|asi que) ")


_DENIES = re.compile(
    r"\b(?:no|ni|sin|tampoco|ningun|todavia|llen[oa]|ocupad[oa]|cerrad[oa]|not|full|closed|taken|unavailable|without)\b|n't\b"
)


def denies(flat: str, at: int) -> bool:
    """Si la cláusula de esa posición niega: “el sábado no tengo” no promete el sábado."""
    start = max((m.end() for m in _CLAUSE.finditer(flat, 0, at)), default=0)
    end = _CLAUSE.search(flat, at)
    return _DENIES.search(flat[start : end.start() if end else len(flat)]) is not None


_OWN_NO = ("cost_promise", "not_assigned", "no_cut")
"""Afirmaciones que ya son una negación."""


def unproven(text: str, evidence: Evidence) -> list[str]:
    """Hechos que una frase da por ciertos sin prueba. Una pregunta no afirma nada."""
    found = []
    # Sin tilde, el “sí” que afirma parece el “si” que pone una condición.
    text = re.sub(r"\bsi, ", "", text)
    for sentence in re.split(r"(?<=[.!;])\s+|(?<=\?)\s*|(?=¿)", text):
        if sentence.rstrip().endswith("?"):
            continue
        for claim in CLAIMS:
            for match in claim.pattern.finditer(sentence):
                cuts = [0, *(m.end() for m in _CLAUSE.finditer(sentence, 0, match.start()))]
                if len(cuts) > 1 and _CONDITION.match(sentence[cuts[-2] :]):
                    cuts.pop()
                # “no cuesta nada” trae su propio “no” y aun así promete.
                end = match.start() if claim.id in _OWN_NO else match.end()
                before = sentence[cuts[-1] : end]
                if claim.id == "cost_promise":
                    # “esperar hasta que vuelvas no te cuesta nada” promete igual.
                    before = re.sub(r"\b(?:until|hasta que|when|cuando|don't)\b", "", before)
                if claim.id == "not_assigned":
                    # “Todavía no” también es parte de lo que afirma.
                    before = re.sub(r"\b(?:todavia|aun|still|yet)\b", "", before)
                if not _HEDGE.search(before) and not claim.proven(evidence):
                    found.append(claim.id)
                    break
    return found


def forbidden(text: str) -> list[str]:
    found = []
    for name, pattern in NEVER.items():
        match = pattern.search(text)
        # “Don't say your PIN out loud” y “no soy una persona” dicen lo contrario.
        negatable = name != "internal_id"
        if match and not (negatable and _NOT_TO.search(text[: match.start()])):
            found.append(name)
    return found
