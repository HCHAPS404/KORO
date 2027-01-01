"use client";

import { useEffect, useState } from "react";
import { useLiveCalls } from "../lib/live.ts";
import { at, type Frame, lengthOf } from "../lib/replay.ts";
import { answerTime, clock } from "../lib/timeline.ts";
import type { Call } from "../lib/types.ts";
import { headline, type Lang, languageName, sectorName, situationName, text } from "../lib/words.ts";
import { Decisions } from "./Decisions.tsx";
import { Proof } from "./Proof.tsx";
import { ScoreView } from "./ScoreView.tsx";
import { Transcript } from "./Transcript.tsx";

const NUMBER = process.env.NEXT_PUBLIC_KORO_NUMBER;
const EXAMPLES = [
  { id: "leak", en: "Ceiling leak at night", es: "Fuga del techo, de noche" },
  { id: "gas", en: "Smell of gas", es: "Olor a gas" },
] as const;
const SPEEDS = [1, 2, 4];

type Choice = { kind: "example"; id: string } | { kind: "call"; id: string };

export function Board() {
  const [lang, setLang] = useState<Lang>("en");
  const { calls, link } = useLiveCalls();
  /** Nulo: seguir la llamada más reciente. */
  const [choice, setChoice] = useState<Choice | null>(null);
  const t = text[lang];

  useEffect(() => {
    const saved = localStorage.getItem("koro-lang");
    if (saved === "es" || (!saved && navigator.language.startsWith("es"))) setLang("es");
  }, []);
  useEffect(() => {
    document.documentElement.lang = lang;
  }, [lang]);

  const latest = calls.find((call) => !call.ended_at) ?? calls[0];
  const chosen = choice?.kind === "call" ? calls.find((call) => call.id === choice.id) : undefined;
  const call = choice?.kind === "example" ? undefined : (chosen ?? latest);
  const example = choice?.kind === "example" ? choice.id : EXAMPLES[0].id;

  return (
    <>
      <header className="top">
        <div className="brand">
          <strong>KORO</strong>
          <span>{t.tagline}</span>
        </div>
        {NUMBER && (
          <a className="number" href={`tel:${NUMBER.replace(/[^+\d]/g, "")}`}>
            {t.callIt}: <b>{NUMBER}</b>
          </a>
        )}
        <div className="langs" role="group" aria-label={t.language}>
          {(["en", "es"] as const).map((item) => (
            <button
              key={item}
              aria-pressed={lang === item}
              onClick={() => {
                setLang(item);
                localStorage.setItem("koro-lang", item);
              }}
            >
              {item === "en" ? "English" : "Español"}
            </button>
          ))}
        </div>
      </header>

      <nav className="picker" aria-label={t.calls}>
        <div>
          <h2>{t.calls}</h2>
          <p className={`link ${link}`} role="status">
            {t[link]}
          </p>
          {calls.map((item) => (
            <button
              key={item.id}
              aria-pressed={call?.id === item.id}
              onClick={() => setChoice({ kind: "call", id: item.id })}
            >
              {!item.ended_at && <i className="dot" />}
              {item.ended_at ? time(item.started_at, lang) : t.onLine}
              <small>{situationName(item, lang) ?? sectorName(item.sector, lang)}</small>
            </button>
          ))}
          {link === "live" && calls.length === 0 && <p className="quiet">{t.noCalls}</p>}
        </div>
        <div>
          <h2>{t.examples}</h2>
          {EXAMPLES.map((item) => (
            <button
              key={item.id}
              aria-pressed={!call && example === item.id}
              onClick={() => setChoice({ kind: "example", id: item.id })}
            >
              {item[lang]}
            </button>
          ))}
        </div>
      </nav>

      {call ? (
        <LiveCall key={call.id} call={call} lang={lang} />
      ) : (
        <Example key={`${example}.${lang}`} name={`${example}.${lang}`} lang={lang} />
      )}
    </>
  );
}

function LiveCall({ call, lang }: { call: Call; lang: Lang }) {
  const [now, setNow] = useState(() => Date.now());
  const over = call.ended_at !== null;
  useEffect(() => {
    if (over) return;
    const timer = setInterval(() => setNow(Date.now()), 250);
    return () => clearInterval(timer);
  }, [over]);
  // Si el reloj de este computador va atrasado, manda lo último que pasó en el servidor.
  const last = Date.parse(call.events.at(-1)?.at ?? call.started_at);
  return <Details call={call} now={Math.max(now, last)} lang={lang} />;
}

function Example({ name, lang }: { name: string; lang: Lang }) {
  const [frames, setFrames] = useState<Frame[]>([]);
  /** Nulo: terminada, con todo a la vista. */
  const [second, setSecond] = useState<number | null>(null);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(1);
  const t = text[lang];
  const length = lengthOf(frames);

  useEffect(() => {
    const stop = new AbortController();
    fetch(`/examples/${name}.json`, { signal: stop.signal })
      .then((reply) => reply.json())
      .then(setFrames)
      .catch(() => {});
    return () => stop.abort();
  }, [name]);

  useEffect(() => {
    if (!playing) return;
    let before = performance.now();
    const timer = setInterval(() => {
      const now = performance.now();
      const passed = ((now - before) / 1000) * speed;
      before = now;
      setSecond((value) => (value ?? 0) + passed);
    }, 100);
    return () => clearInterval(timer);
  }, [playing, speed]);

  useEffect(() => {
    if (second !== null && length && second >= length) {
      setPlaying(false);
      setSecond(null);
    }
  }, [second, length]);

  if (!frames.length) return <main className="loading" />;
  const shown = second ?? length;
  const call = at(frames, shown);
  return (
    <Details call={call} now={Date.parse(call.started_at) + shown * 1000} lang={lang} length={length}>
      <div className="player">
        <button
          className="play"
          onClick={() => {
            if (second === null) setSecond(0);
            setPlaying(!playing);
          }}
        >
          {playing ? t.pause : t.play}
        </button>
        <div role="group" aria-label={t.speed}>
          {SPEEDS.map((item) => (
            <button key={item} aria-pressed={speed === item} onClick={() => setSpeed(item)}>
              {item}×
            </button>
          ))}
        </div>
        <p>{t.exampleNote}</p>
      </div>
    </Details>
  );
}

function Details(props: {
  call: Call;
  now: number;
  lang: Lang;
  length?: number;
  children?: React.ReactNode;
}) {
  const { call, now, lang } = props;
  const t = text[lang];
  const end = call.ended_at ? Date.parse(call.ended_at) : now;
  const wait = answerTime(call);
  const tone = call.emergency ? "danger" : call.status === "verified_done" ? "done" : "";
  return (
    <main className={tone}>
      <section className="now">
        <h1>{headline(call, lang)}</h1>
        <dl>
          <dd>{situationName(call, lang) ?? sectorName(call.sector, lang)}</dd>
          <dd>{languageName(call.language, lang)}</dd>
          <dd className="clock">{clock((end - Date.parse(call.started_at)) / 1000)}</dd>
          {call.verified && <dd>{t.pinOk}</dd>}
          {call.simulated && <dd>{t.simulator}</dd>}
          {wait !== null && (
            <dd title={t.answerNote}>
              {t.answer}: {(wait / 1000).toFixed(1)} s
            </dd>
          )}
        </dl>
        {props.children}
      </section>
      <ScoreView call={call} now={now} lang={lang} length={props.length} />
      <div className="under">
        {call.private ? (
          <Transcript call={call} lang={lang} />
        ) : (
          <div>
            <Decisions call={call} lang={lang} />
            <p className="quiet">{t.private}</p>
          </div>
        )}
        <div>
          <Proof call={call} now={now} lang={lang} />
          {call.private && <Decisions call={call} lang={lang} />}
        </div>
      </div>
    </main>
  );
}

function time(iso: string, lang: Lang): string {
  return new Date(iso).toLocaleTimeString(lang, { hour: "numeric", minute: "2-digit" });
}
