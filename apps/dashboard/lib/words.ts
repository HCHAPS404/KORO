/** Todo lo que el panel dice, en inglés y español. Lo que no está aquí sale del nombre interno. */

import type { Call, CallEvent } from "./types.ts";

export type Lang = "en" | "es";

const TOOLS: Record<string, [en: string, es: string, enNow: string, esNow: string]> = {
  verificar_pin: ["Check the PIN", "Comprobar el PIN", "checking the PIN", "está comprobando el PIN"],
  crear_orden: ["Create the order", "Crear la orden", "creating the order", "está creando la orden"],
  crear_reporte: ["File the report", "Crear el reporte", "filing the report", "está creando el reporte"],
  llamar_tecnico: ["Call the technician", "Llamar al técnico", "calling the technician", "está llamando al técnico"],
  enviar_sms: ["Send the text message", "Enviar el SMS", "sending the text message", "está enviando el SMS"],
  reservar_visita: ["Book the visit", "Reservar la visita", "booking the visit", "está reservando la visita"],
  consultar_estado: ["Look up the status", "Consultar el estado", "looking up the status", "está consultando el estado"],
  consultar_reporte: ["Look up the report", "Consultar el reporte", "looking up the report", "está consultando el reporte"],
  consultar_cuenta: ["Look up the account", "Consultar la cuenta", "looking up the account", "está consultando la cuenta"],
  pedir_ubicacion: ["Get the location", "Recibir la ubicación", "waiting for the location", "está esperando la ubicación"],
  traspasar_humano: ["Reach a person", "Pasar a una persona", "reaching a person", "está buscando a una persona"],
};

const ROLES: Record<string, [string, string]> = {
  reception: ["Reception", "Recepción"],
  dispatch: ["Dispatch", "Despacho"],
  agenda: ["Scheduling", "Agenda"],
  registry: ["Registry", "Registro"],
  safety: ["Fixed protocol", "Protocolo fijo"],
  technician_outbound: ["Technician call", "Llamada al técnico"],
  human: ["a person", "una persona"],
};

const SECTORS: Record<string, [string, string]> = {
  buildings: ["Rental buildings, after hours", "Edificios de alquiler, fuera de horario"],
  roadside: ["Roadside assistance", "Asistencia en carretera"],
  municipal: ["Non-emergency city line", "Línea municipal"],
  utilities: ["Water, power and gas", "Agua, luz y gas"],
};

const FIELDS_ES: Record<string, string> = {
  unit: "Unidad", location: "Ubicación", membership: "Socio", account_number: "Número de cuenta",
  problem: "Problema", leak_source: "Por dónde entra", near_electricity: "Cerca de electricidad",
  still_flowing: "Sigue saliendo", started_at: "Desde cuándo", valve_closed: "Llave cerrada",
  entry_allowed: "Permiso para entrar", vehicle: "Vehículo", risk: "Riesgo", in_traffic: "En el tráfico",
  order_number: "Número de orden", report_number: "Número de reporte", visit_slot: "Horario",
  callback_allowed: "Se puede devolver la llamada", medical_need: "Necesidad médica", tow_to: "Llevar a",
  someone_at_risk: "Alguien en riesgo", whole_building: "Todo el edificio", noise_type: "Tipo de ruido",
  noise_origin: "De dónde viene", happening_now: "Está pasando ahora", still_happening: "Sigue pasando",
  neighbors: "También a los vecinos", wires_down: "Cables caídos", blocks_street: "Tapa la calle",
  spare_tire: "Llanta de repuesto", fuel_type: "Combustible", keys_visible: "Llaves a la vista",
  someone_inside: "Alguien adentro", who: "Quién", concern: "Motivo", source: "Origen",
};

const DANGERS_ES: Record<string, string> = {
  gas_smell: "Olor a gas", gas_leak: "Fuga de gas", fire_smoke: "Fuego o humo", carbon_monoxide: "Monóxido de carbono",
  electric_hazard: "Peligro eléctrico", person_hurt: "Alguien herido", person_trapped: "Alguien atrapado",
  violence: "Violencia", self_harm: "Riesgo de hacerse daño", power_line: "Cable de luz caído",
  rising_water: "El agua sube", road_collapse: "La vía se hunde", structural_collapse: "Riesgo de derrumbe",
  traffic_danger: "Peligro por el tráfico", fuel_leak: "Fuga de combustible",
  hazardous_spill: "Derrame peligroso", medical_device: "Equipo médico sin luz",
};

const LANGUAGES: Record<string, [string, string]> = {
  es: ["Spanish", "español"], en: ["English", "inglés"], fr: ["French", "francés"],
  de: ["German", "alemán"], ja: ["Japanese", "japonés"], ru: ["Russian", "ruso"],
  ko: ["Korean", "coreano"], pl: ["Polish", "polaco"], no: ["Norwegian", "noruego"],
  zh: ["Mandarin Chinese", "chino mandarín"],
};

export const text = {
  en: {
    tagline: "A choir of voice specialists on one phone call",
    live: "Listening for calls", connecting: "Connecting to KORO", lost: "Connection lost, retrying",
    off: "Not connected to a KORO server", bad_key: "That key isn't valid: showing the public view",
    calls: "Calls", examples: "Example calls", exampleNote: "Recorded in the simulator with scripted replies. Times are not measurements.",
    onLine: "On the line", play: "Play the call", pause: "Pause", speed: "Speed",
    callIt: "Call KORO", noCalls: "No calls yet. The next one appears here as it happens.",
    caller: "Caller", voices: "Voices", work: "Work", conversation: "Conversation",
    keypad: "Keypad digits are never shown.", private: "What was said is hidden on the public view.",
    interrupted: "interrupted", proof: "What KORO checked",
    proofNote: "KORO may only say “done” when every required step here is checked.",
    waiting: "Not started", running: "In progress", proven: "Checked", failed: "Didn't work",
    order: "Order", arrival: "Arrives", visit: "Visit", delivered: "Delivered", connected: "Connected",
    facts: "What the caller told KORO", confirmed: "confirmed", unconfirmed: "not confirmed yet",
    fromTool: "from the system", yes: "Yes", no: "No",
    decisions: "How KORO decided", answer: "Typical time to start answering",
    answerNote: "median, without Twilio's own delay", voice: "Why this voice", language: "Language",
    showAll: "Show every step", showLess: "Show fewer", simulator: "Simulator", pinOk: "PIN verified",
  },
  es: {
    tagline: "Un coro de especialistas de voz en una sola llamada",
    live: "Esperando llamadas", connecting: "Conectando con KORO", lost: "Se perdió la conexión, reintentando",
    off: "Sin conexión a un servidor de KORO", bad_key: "Esa llave no sirve: esta es la vista pública",
    calls: "Llamadas", examples: "Llamadas de ejemplo", exampleNote: "Grabadas en el simulador con respuestas de guion. Los tiempos no son mediciones.",
    onLine: "En línea", play: "Reproducir la llamada", pause: "Pausar", speed: "Velocidad",
    callIt: "Llama a KORO", noCalls: "Todavía no hay llamadas. La próxima aparece aquí mientras ocurre.",
    caller: "Quien llama", voices: "Voces", work: "Trabajo", conversation: "Conversación",
    keypad: "Lo que se marca en el teclado nunca se muestra.", private: "Lo que se dijo está oculto en la vista pública.",
    interrupted: "interrumpida", proof: "Lo que KORO comprobó",
    proofNote: "KORO solo puede decir “listo” cuando cada paso obligatorio está comprobado.",
    waiting: "Sin empezar", running: "En curso", proven: "Comprobado", failed: "No funcionó",
    order: "Orden", arrival: "Llega", visit: "Visita", delivered: "Entregado", connected: "Conectada",
    facts: "Lo que contó quien llama", confirmed: "confirmado", unconfirmed: "sin confirmar",
    fromTool: "del sistema", yes: "Sí", no: "No",
    decisions: "Cómo decidió KORO", answer: "Lo que suele tardar en empezar a contestar",
    answerNote: "mediana, sin la demora propia de Twilio", voice: "Por qué esta voz", language: "Idioma",
    showAll: "Ver todos los pasos", showLess: "Ver menos", simulator: "Simulador", pinOk: "PIN verificado",
  },
} as const;

const pick = (pair: readonly string[] | undefined, lang: Lang, name: string) =>
  pair?.[lang === "en" ? 0 : 1] ?? plain(name);

/** `leak_source` pasa a “Leak source”. */
export function plain(name: string): string {
  const words = name.replaceAll("_", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export const toolName = (tool: string, lang: Lang) => pick(TOOLS[tool], lang, tool);
export const roleName = (role: string, lang: Lang) => pick(ROLES[role], lang, role);
export const sectorName = (sector: string, lang: Lang) => pick(SECTORS[sector], lang, sector);
export const languageName = (code: string, lang: Lang) => pick(LANGUAGES[code], lang, code);
export const fieldName = (name: string, lang: Lang) =>
  lang === "es" ? (FIELDS_ES[name] ?? plain(name)) : plain(name);
/** El árbol del paquete solo tiene nombres en español; el id está en inglés. */
export const situationName = (call: Call, lang: Lang) =>
  call.situation && (lang === "es" ? call.situation.label : plain(call.situation.id));

/** Las reglas de voices.yaml están en español. Una nueva sale tal cual hasta traducirla aquí. */
const REASONS: [RegExp, string][] = [
  [/^Quien llama habla de peligro/, "The caller mentions danger, distress or a hurry: short sentences"],
  [/^Quien llama dice que oye mal/, "The caller says they hear poorly: a lower voice and pauses"],
  [/^Voz (femenina|masculina) adulta: el cambio de especialista se oye/, "A clearly different voice, so the change of specialist can be heard"],
  [/^Voz femenina adulta, distinta de la de (.+)$/, "A voice that can't be mistaken for $1"],
  [/es la primera voz de este paquete$/, "An adult, mid-tone voice: the first one callers hear"],
  [/solo para llamar/, "Used only for calls to the technician"],
];

export function voiceReason(reason: string, lang: Lang): string {
  if (lang === "es") return reason;
  for (const [pattern, english] of REASONS) {
    const found = pattern.exec(reason);
    if (found) return english.replace("$1", found[1] ?? "");
  }
  return reason;
}

export const nameOf = (call: Call, role: string, lang: Lang) =>
  role === "human" || role === "safety"
    ? roleName(role, lang)
    : (call.cast.find((item) => item.role === role)?.name ?? roleName(role, lang));

/** Lo que está pasando, en una frase. */
export function headline(call: Call, lang: Lang): string {
  const en = lang === "en";
  if (call.status === "handed_to_human") return en ? "A person has the call" : "Una persona tiene la llamada";
  if (call.status === "verified_done") return en ? "Done, and checked" : "Listo, y comprobado";
  if (call.status === "abandoned" || call.ended_at)
    return en ? "The call ended before the work was done" : "La llamada terminó antes de completar el trabajo";
  if (call.emergency) return en ? "Danger: bringing in a person" : "Peligro: buscando a una persona";
  const name = nameOf(call, call.active, lang);
  const pending = call.actions.findLast((action) => action.status === "pending");
  const doing = pending && TOOLS[pending.tool];
  if (doing) return en ? `${name} is ${doing[2]}` : `${name} ${doing[3]}`;
  return en ? `${name} is on the call` : `${name} está en la llamada`;
}

export interface Step {
  title: string;
  detail?: string;
  tone?: "stop" | "good";
  /** Los que cuentan la historia; el resto sale al pedir todos. */
  main: boolean;
}

/** Un evento del motor, dicho para una persona. */
export function explain(event: CallEvent, call: Call, lang: Lang): Step {
  const en = lang === "en";
  const data = event.data;
  const say = (name: string) => String(data[name] ?? "");
  switch (event.kind) {
    case "branch": {
      const sure = typeof data.confidence === "number" ? `${Math.round(data.confidence * 100)} %` : undefined;
      return {
        title: en ? "Understood the situation" : "Entendió la situación",
        detail: [data.leaf && lang === "en" ? plain(say("leaf")) : "", sure && (en ? `${sure} sure` : `${sure} de confianza`)].filter(Boolean).join(", "),
        main: true,
      };
    }
    case "language":
      return { title: en ? `Switched to ${languageName(say("language"), lang)}` : `Cambió a ${languageName(say("language"), lang)}`, main: true };
    case "handoff": {
      const from = nameOf(call, say("from_role"), lang);
      const to = nameOf(call, say("to"), lang);
      if (data.approved) return { title: en ? `Server approved: ${from} to ${to}` : `El servidor aprobó: de ${from} a ${to}`, main: true };
      return {
        title: en ? `Server refused: ${from} to ${to}` : `El servidor negó: de ${from} a ${to}`,
        detail: say("reason") === "pin_required" ? (en ? "The PIN comes first" : "Primero va el PIN") : undefined,
        tone: "stop", main: true,
      };
    }
    case "tool_result": {
      const name = toolName(say("tool"), lang);
      const t = text[lang];
      const internal = !TOOLS[say("tool")];
      if (say("tool") === "buscar_cliente")
        return { title: en ? "Looked up the phone number" : "Buscó el número de teléfono", main: false };
      if (data.status === "denied")
        return { title: `${name}: ${en ? "refused by the server" : "negado por el servidor"}`, tone: "stop", main: true };
      if (data.verified) return { title: `${name}: ${t.proven.toLowerCase()}`, tone: "good", main: !internal };
      if (data.status === "pending") return { title: `${name}: ${t.running.toLowerCase()}`, main: !internal };
      return { title: `${name}: ${t.failed.toLowerCase()}`, tone: "stop", main: true };
    }
    case "blocked":
      return { title: en ? "Guard stopped a sentence before it was spoken" : "La guardia frenó una frase antes de que sonara", tone: "stop", main: true };
    case "protocol":
      return { title: en ? "Danger heard: the fixed protocol took over" : "Oyó un peligro: tomó el control el protocolo fijo", detail: data.trigger ? (!en && DANGERS_ES[say("trigger")]) || plain(say("trigger")) : undefined, tone: "stop", main: true };
    case "danger_check":
      return { title: en ? "Possible danger: asked the caller directly" : "Posible peligro: se lo preguntó a quien llama", main: true };
    case "verified_done":
      return { title: en ? "Every required step is checked: KORO may say “done”" : "Todo lo obligatorio está comprobado: KORO puede decir “listo”", tone: "good", main: true };
    case "call_limit":
      return { title: en ? "Time limit reached" : "Llegó al límite de tiempo", main: true };
    case "call_resumed":
      return { title: en ? "The connection dropped and KORO picked up where it was" : "Se cortó la conexión y KORO siguió donde iba", main: true };
    case "call_ended":
      return { title: en ? "The call ended" : "Terminó la llamada", main: true };
    case "voice":
      return { title: en ? "Changed voice" : "Cambió de voz", detail: data.reason ? voiceReason(say("reason"), lang) : undefined, main: false };
    case "turn_finished": {
      const scripted = data.model === "guion";
      return {
        title: en ? `${nameOf(call, say("role"), lang)} finished a turn` : `${nameOf(call, say("role"), lang)} terminó un turno`,
        detail: scripted ? (en ? "Scripted reply" : "Respuesta de guion") : `${say("model")}, ${event.latency_ms} ms`,
        main: false,
      };
    }
    case "turn_failed":
      return { title: en ? "A reply failed" : "Falló una respuesta", tone: "stop", main: true };
    case "first_speech":
      return { title: en ? "Started answering" : "Empezó a contestar", detail: `${event.latency_ms} ms`, main: false };
    default:
      return { title: plain(event.kind), main: false };
  }
}
