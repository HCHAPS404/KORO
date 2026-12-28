import { score } from "../lib/timeline.ts";
import type { Call, Scalar } from "../lib/types.ts";
import { fieldName, type Lang, text, toolName } from "../lib/words.ts";
import { Mark } from "./ScoreView.tsx";

export function Proof({ call, now, lang }: { call: Call; now: number; lang: Lang }) {
  const t = text[lang];
  const { work } = score(call, now);
  return (
    <section className="proof">
      <h2>{t.proof}</h2>
      <p className="quiet">{t.proofNote}</p>
      <ul>
        {work.map((item) => (
          <li key={item.tool} className={item.state}>
            <Mark state={item.state} />
            <span>
              {toolName(item.tool, lang)}
              <small>{t[item.state]}</small>
            </span>
            <b>{result(call, item.tool, lang)}</b>
          </li>
        ))}
      </ul>
      {call.fields.length > 0 && (
        <>
          <h2>{t.facts}</h2>
          <dl>
            {call.fields.map((field) => (
              <div key={field.name}>
                <dt>{fieldName(field.name, lang)}</dt>
                <dd>
                  {call.private && value(field.value, lang)}
                  <small>
                    {field.source === "tool" ? t.fromTool : field.confirmed ? t.confirmed : t.unconfirmed}
                  </small>
                </dd>
              </div>
            ))}
          </dl>
        </>
      )}
    </section>
  );
}

/** Lo que devolvió el sistema, no lo que dijo el modelo. */
function result(call: Call, tool: string, lang: Lang): string {
  const t = text[lang];
  const data = call.actions.findLast((action) => action.tool === tool && action.verified)?.data;
  if (!data) return "";
  const has = (name: string) => (typeof data[name] === "string" ? (data[name] as string) : "");
  if (has("delivery") === "delivered") return t.delivered;
  if (data.connected === true) return t.connected;
  if (has("arrival")) return `${t.arrival} ${hour(has("arrival"))}`;
  if (has("start")) return `${t.visit} ${day(has("start"), lang)}, ${hour(has("start"))}`;
  return has("order_number") || has("report_number");
}

/** La hora del negocio, como viene escrita: no la de quien mira el panel. */
const hour = (iso: string) => iso.slice(11, 16);

function day(iso: string, lang: Lang): string {
  const date = new Date(`${iso.slice(0, 10)}T00:00:00Z`);
  return date.toLocaleDateString(lang, { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" });
}

function value(raw: Scalar | null, lang: Lang): string {
  if (typeof raw === "boolean") return raw ? text[lang].yes : text[lang].no;
  return String(raw ?? "");
}
