/** De una llamada a barras sobre una línea de tiempo, en segundos desde que entró. */

import type { Call, Role } from "./types.ts";

export interface Bar {
  start: number;
  end: number;
  text?: string | null;
  interrupted?: boolean;
}

export interface Work {
  tool: string;
  /** Vacía si todavía no empieza. */
  bar: Bar | null;
  state: "waiting" | "running" | "proven" | "failed";
}

export interface Score {
  caller: Bar[];
  voices: { role: Role; name: string; bars: Bar[] }[];
  work: Work[];
  /** Segundos que lleva o que duró. */
  length: number;
  /** Segundos que cubre el dibujo: en vivo deja aire a la derecha. */
  axis: number;
}

/** Pasos internos: no son trabajo que quien llama haya pedido. */
const INTERNAL = new Set(["buscar_cliente", "ver_horarios", "estado_sms"]);
const FAILED = new Set(["error", "timeout"]);

export function score(call: Call, now: number): Score {
  const zero = Date.parse(call.started_at);
  const since = (at: string) => Math.max(0, (Date.parse(at) - zero) / 1000);
  const caller: Bar[] = [];
  const spoken = new Map<Role, Bar[]>();
  let quiet = 0;
  for (const turn of call.turns) {
    if (!turn.at) continue;
    const at = since(turn.at);
    if (turn.speaker === "caller") {
      // La frase llega cuando termina de decirse.
      caller.push({ start: Math.max(0, at - turn.seconds), end: at, text: turn.text });
      continue;
    }
    // KORO manda el texto de golpe y Twilio lo dice en orden: una frase espera a la anterior.
    const start = Math.max(at, quiet);
    quiet = start + turn.seconds;
    const role = turn.role ?? "reception";
    const bars = spoken.get(role) ?? [];
    bars.push({ start, end: quiet, text: turn.text, interrupted: turn.interrupted });
    spoken.set(role, bars);
  }
  const ended = call.ended_at ? since(call.ended_at) : null;
  const length = ended ?? Math.max(0, (now - zero) / 1000);
  const axis = ended === null ? Math.max(length * 1.2, 30) : Math.max(length, 10);
  // Lo que KORO ya mandó pero todavía no suena no se dibuja.
  const cut = (bars: Bar[]) =>
    bars.filter((bar) => bar.start < length).map((bar) => ({ ...bar, end: Math.min(bar.end, length) }));

  const voices = call.cast
    .filter((item) => spoken.has(item.role) || item.role !== "technician_outbound")
    .filter((item) => item.role !== "safety" || call.emergency)
    .map((item) => ({ ...item, bars: cut(spoken.get(item.role) ?? []) }));
  return { caller: cut(caller), voices, work: work(call, since, length), length, axis };
}

function work(call: Call, since: (at: string) => number, length: number): Work[] {
  const required = call.emergency ? ["traspasar_humano"] : (call.situation?.required_actions ?? []);
  const done = call.actions.map((action) => action.tool).filter((tool) => !INTERNAL.has(tool));
  const tools = [...new Set([...done.filter((tool) => !required.includes(tool)), ...required])];
  return tools.map((tool) => {
    const reports = call.events.filter((e) => e.kind === "tool_result" && e.data.tool === tool);
    const tried = reports.filter((e) => e.data.status !== "denied");
    const last = call.actions.findLast((action) => action.tool === tool);
    const first = tried[0];
    if (!last || !first) return { tool, bar: null, state: "waiting" };
    const start = Math.max(0, since(first.at) - (first.latency_ms ?? 0) / 1000);
    const running = last.status === "pending";
    const end = running ? length : since(last.updated_at);
    const state = running ? "running" : last.verified ? "proven" : FAILED.has(last.status) ? "failed" : "waiting";
    return { tool, bar: { start, end: Math.max(end, start) }, state };
  });
}

/** Lo que tardó KORO en empezar a contestar, sin contar a Twilio. Nulo si fue un guion. */
export function answerTime(call: Call): number | null {
  if (call.events.some((e) => e.data.model === "guion")) return null;
  const waits = call.events
    .filter((e) => e.kind === "first_speech" && e.latency_ms !== null)
    .map((e) => e.latency_ms as number)
    .sort((a, b) => a - b);
  if (!waits.length) return null;
  const middle = waits.length >> 1;
  return waits.length % 2 ? waits[middle]! : Math.round((waits[middle - 1]! + waits[middle]!) / 2);
}

export function clock(seconds: number): string {
  const whole = Math.max(0, Math.floor(seconds));
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, "0")}`;
}
