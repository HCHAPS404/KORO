import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { test } from "node:test";
import { at, type Frame, lengthOf } from "../lib/replay.ts";
import { answerTime, clock, score } from "../lib/timeline.ts";
import type { Call } from "../lib/types.ts";
import { explain, headline } from "../lib/words.ts";

const folder = new URL("../public/examples/", import.meta.url);
const load = (name: string) => JSON.parse(readFileSync(new URL(name, folder), "utf8")) as Frame[];
const nowAt = (call: Call, second: number) => Date.parse(call.started_at) + second * 1000;

test("la fuga termina con todo comprobado", () => {
  const frames = load("leak.en.json");
  const end = lengthOf(frames);
  const call = at(frames, end);
  const drawn = score(call, nowAt(call, end));
  assert.equal(headline(call, "en"), "Done, and checked");
  assert.deepEqual(
    drawn.work.map((item) => [item.tool, item.state]),
    [["verificar_pin", "proven"], ["crear_orden", "proven"], ["llamar_tecnico", "proven"], ["enviar_sms", "proven"]],
  );
  assert.equal(answerTime(call), null, "un guion no mide nada");
});

test("a mitad de la llamada, el técnico sigue en curso y nada dice listo", () => {
  const frames = load("leak.en.json");
  const second = frames.find((frame) => frame.change.actions?.at(-1)?.tool === "llamar_tecnico")!.second + 1;
  const call = at(frames, second);
  assert.equal(headline(call, "en"), "Marco is calling the technician");
  const states = score(call, nowAt(call, second)).work.map((item) => item.state);
  assert.deepEqual(states, ["proven", "proven", "running", "waiting"]);
});

test("un peligro solo pide llegar a una persona", () => {
  const frames = load("gas.en.json");
  const call = at(frames, lengthOf(frames));
  assert.equal(headline(call, "en"), "A person has the call");
  assert.deepEqual(score(call, nowAt(call, 30)).work.map((item) => item.tool), ["traspasar_humano"]);
});

test("en ningún ejemplo dos frases de KORO suenan a la vez ni pasan del final", () => {
  for (const name of readdirSync(folder)) {
    const frames = load(name);
    const call = at(frames, lengthOf(frames));
    const drawn = score(call, nowAt(call, lengthOf(frames)));
    const bars = drawn.voices.flatMap((voice) => voice.bars).sort((a, b) => a.start - b.start);
    for (const [i, bar] of bars.entries()) {
      assert.ok(bar.end <= drawn.length);
      const next = bars[i + 1];
      if (next) assert.ok(bar.end <= next.start + 0.001, name);
    }
  }
});

test("todo evento grabado tiene una frase en los dos idiomas", () => {
  for (const name of readdirSync(folder)) {
    const frames = load(name);
    const call = at(frames, lengthOf(frames));
    for (const event of call.events)
      for (const lang of ["en", "es"] as const) assert.doesNotMatch(explain(event, call, lang).title, /_|undefined/);
  }
});

test("el reloj", () => {
  assert.equal(clock(0), "0:00");
  assert.equal(clock(125.9), "2:05");
});
