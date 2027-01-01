/** Lo que manda el servidor. Su gemelo en Python: src/koro/runtime/panel.py, `CallView`. */

export type Role = "reception" | "dispatch" | "agenda" | "registry" | "safety" | "technician_outbound";
export type Status = "open" | "verified_done" | "handed_to_human" | "abandoned";
export type ToolStatus = "ok" | "pending" | "error" | "timeout" | "denied";
export type Scalar = string | number | boolean;

export interface Turn {
  speaker: "caller" | "koro";
  role: Role | null;
  at: string | null;
  seconds: number;
  interrupted: boolean;
  text: string | null;
}

export interface Action {
  tool: string;
  status: ToolStatus;
  verified: boolean;
  requested_by: Role;
  updated_at: string;
  data: Record<string, unknown>;
}

export interface CallEvent {
  at: string;
  layer: string;
  kind: string;
  latency_ms: number | null;
  data: Record<string, unknown>;
}

export interface Call {
  id: string;
  sector: string;
  simulated: boolean;
  /** Verdadero si trae lo que se dijo: solo con la llave del panel. */
  private: boolean;
  started_at: string;
  ended_at: string | null;
  language: string;
  urgency: "emergency" | "urgent" | "routine" | null;
  emergency: boolean;
  danger: string | null;
  status: Status;
  verified: boolean;
  active: Role;
  voice_reason: string;
  pace: "slow" | "medium" | "fast";
  cast: { role: Role; name: string }[];
  situation: { id: string; label: string; required_actions: string[] } | null;
  turns: Turn[];
  fields: { name: string; confirmed: boolean; source: string; value: Scalar | null }[];
  actions: Action[];
  handoffs: { from_role: Role; to: Role | "human"; approved: boolean; at: string }[];
  events: CallEvent[];
}
