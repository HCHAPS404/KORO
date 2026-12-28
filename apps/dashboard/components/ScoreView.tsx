import { type Bar, clock, score } from "../lib/timeline.ts";
import type { Call } from "../lib/types.ts";
import { type Lang, roleName, text, toolName } from "../lib/words.ts";

/** La llamada como una partitura: una línea por voz y, debajo, una por trabajo. */
export function ScoreView(props: { call: Call; now: number; lang: Lang; length?: number }) {
  const { call, now, lang } = props;
  const t = text[lang];
  const drawn = score(call, now);
  // Un ejemplo se dibuja desde el principio con su largo final: así las barras no se encogen.
  const length = props.length ?? drawn.axis;
  const x = (second: number) => `${Math.min(100, (second / length) * 100)}%`;
  const place = (bar: Bar) => ({ left: x(bar.start), width: `max(4px, ${x(bar.end - bar.start)})` });
  const head = (now - Date.parse(call.started_at)) / 1000;
  const every = [10, 15, 30, 60, 120].find((step) => length / step <= 7) ?? 300;
  const ticks = Array.from({ length: Math.floor(length / every) + 1 }, (_, i) => i * every);

  return (
    <section className="score" aria-label={`${t.voices}, ${t.work}`}>
      <div className="grid" aria-hidden>
        {ticks.map((second) => (
          <span key={second} style={{ left: x(second) }}>
            {clock(second)}
          </span>
        ))}
        {!call.ended_at && head < length && <b style={{ left: x(head) }} />}
      </div>
      <Row name={t.caller} className="caller">
        {drawn.caller.map((bar, i) => (
          <i key={i} style={place(bar)} title={bar.text ?? undefined} />
        ))}
      </Row>
      {drawn.voices.map((voice) => {
        const on = call.active === voice.role && !call.ended_at;
        return (
          <Row
            key={voice.role}
            name={voice.role === "safety" ? roleName("safety", lang) : voice.name}
            note={voice.role === "safety" ? undefined : roleName(voice.role, lang)}
            className={`voice ${voice.role} ${on ? "on" : ""} ${voice.bars.length ? "" : "rest"}`}
          >
            {voice.bars.map((bar, i) => (
              <i
                key={i}
                className={bar.interrupted ? "cut" : ""}
                style={place(bar)}
                title={bar.text ?? undefined}
              />
            ))}
          </Row>
        );
      })}
      {drawn.work.map((item, i) => (
        <Row
          key={item.tool}
          name={toolName(item.tool, lang)}
          className={`work ${item.state} ${i === 0 ? "first" : ""}`}
        >
          {item.bar && (
            <i style={place(item.bar)} className={item.bar.end / length > 0.85 ? "late" : ""}>
              <em>
                <Mark state={item.state} /> {t[item.state]}
              </em>
            </i>
          )}
        </Row>
      ))}
    </section>
  );
}

function Row(props: { name: string; note?: string; className: string; children: React.ReactNode }) {
  return (
    <div className={`row ${props.className}`}>
      <h3>
        {props.name}
        {props.note && <small>{props.note}</small>}
      </h3>
      <div>{props.children}</div>
    </div>
  );
}

export function Mark({ state }: { state: "waiting" | "running" | "proven" | "failed" }) {
  return (
    <svg className={`mark ${state}`} viewBox="0 0 20 20" aria-hidden>
      <circle cx="10" cy="10" r="8.5" />
      {state === "proven" && <path d="M5.8 10.4l2.9 2.9 5.6-6.4" />}
      {state === "failed" && <path d="M6.8 6.8l6.4 6.4M13.2 6.8l-6.4 6.4" />}
    </svg>
  );
}
