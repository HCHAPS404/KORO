import type { Call, Turn } from "../lib/types.ts";
import { type Lang, nameOf, roleName, text } from "../lib/words.ts";

export function Transcript({ call, lang }: { call: Call; lang: Lang }) {
  const t = text[lang];
  const turns = inOrder(call.turns);
  return (
    <section className="talk">
      <h2>{t.conversation}</h2>
      <ol lang={call.language}>
          {turns.map((turn, i) => {
            const role = turn.role ?? "reception";
            const before = turns[i - 1];
            const same = before?.speaker === turn.speaker && before.role === turn.role;
            const who =
              turn.speaker === "caller" ? t.caller : role === "safety" ? roleName("safety", lang) : nameOf(call, role, lang);
            return (
              <li key={i} className={turn.speaker === "caller" ? "caller" : `voice ${role}`}>
                {!same && <h3>{who}</h3>}
                <p>
                  {turn.text}
                  {turn.interrupted && <small> ({t.interrupted})</small>}
                </p>
              </li>
            );
          })}
        </ol>
      <p className="quiet">{t.keypad}</p>
    </section>
  );
}

/** KORO contesta a un peligro a media frase, antes de que llegue entera. Aquí va primero la frase. */
function inOrder(turns: Turn[]): Turn[] {
  const sorted = [...turns];
  for (let i = 1; i < sorted.length; i++) {
    const [said, answer] = [sorted[i]!, sorted[i - 1]!];
    if (said.speaker !== "caller" || answer.role !== "safety" || !said.at || !answer.at) continue;
    const began = Date.parse(said.at) - (said.seconds + 1) * 1000;
    if (began <= Date.parse(answer.at)) [sorted[i - 1], sorted[i]] = [said, answer];
  }
  return sorted;
}
