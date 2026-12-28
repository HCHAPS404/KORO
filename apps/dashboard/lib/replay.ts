/** Las llamadas grabadas con `python -m koro.relay_sim.record`. */

import type { Call } from "./types.ts";

export interface Frame {
  second: number;
  change: Partial<Call>;
}

/** Cómo se veía la llamada en ese segundo. */
export function at(frames: Frame[], second: number): Call {
  let call = {} as Call;
  for (const [index, frame] of frames.entries()) {
    if (index > 0 && frame.second > second) break;
    call = { ...call, ...frame.change };
  }
  return call;
}

export function lengthOf(frames: Frame[]): number {
  return frames.at(-1)?.second ?? 0;
}
