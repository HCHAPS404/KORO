"use client";

import { useState } from "react";
import { clock } from "../lib/timeline.ts";
import type { Call } from "../lib/types.ts";
import { explain, type Lang, text, voiceReason } from "../lib/words.ts";

export function Decisions({ call, lang }: { call: Call; lang: Lang }) {
  const [all, setAll] = useState(false);
  const t = text[lang];
  const zero = Date.parse(call.started_at);
  const steps = call.events
    .map((event) => ({ second: (Date.parse(event.at) - zero) / 1000, ...explain(event, call, lang) }))
    .filter((step) => all || step.main);
  return (
    <section className="decisions">
      <h2>{t.decisions}</h2>
      <ol>
        {steps.map((step, i) => (
          <li key={i} className={step.tone}>
            <time>{clock(step.second)}</time>
            <span>
              {step.title}
              {step.detail && <small>{step.detail}</small>}
            </span>
          </li>
        ))}
      </ol>
      <button onClick={() => setAll(!all)}>{all ? t.showLess : t.showAll}</button>
      <p className="quiet">
        {t.voice}: {voiceReason(call.voice_reason, lang)}
      </p>
    </section>
  );
}
