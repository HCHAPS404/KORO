"use client";

import { useEffect, useState } from "react";
import type { Call } from "./types.ts";

export type Link = "off" | "connecting" | "live" | "lost" | "bad_key";

const SERVER = (
  process.env.NEXT_PUBLIC_KORO_URL ??
  (process.env.NODE_ENV === "development" ? "http://127.0.0.1:8000" : "")
).replace(/\/+$/, "");

/** Más que el latido del servidor (15 s): si no llega nada, la conexión murió sin avisar. */
const SILENCE_MS = 40_000;

/** La llave va después del `#`: el navegador no la manda a nadie ni queda en registros. */
function keyFromAddress(): string {
  return new URLSearchParams(location.hash.slice(1)).get("key") ?? "";
}

export function useLiveCalls(): { calls: Call[]; link: Link } {
  const [calls, setCalls] = useState<Map<string, Call>>(new Map());
  const [link, setLink] = useState<Link>(SERVER ? "connecting" : "off");

  useEffect(() => {
    if (!SERVER) return;
    let stop = new AbortController();
    const start = () => {
      stop.abort();
      stop = new AbortController();
      setCalls(new Map());
      void listen(stop.signal, keyFromAddress());
    };

    async function listen(signal: AbortSignal, key: string) {
      let wait = 1000;
      let refused = false;
      while (!signal.aborted) {
        const quiet = new AbortController();
        let timer = setTimeout(() => quiet.abort(), SILENCE_MS);
        try {
          const reply = await fetch(`${SERVER}/panel/calls`, {
            headers: key && !refused ? { Authorization: `Bearer ${key}` } : {},
            signal: AbortSignal.any([signal, quiet.signal]),
          });
          if (reply.status === 401 && !refused) {
            refused = true; // Sigue con la vista pública.
            continue;
          }
          if (!reply.ok || !reply.body) throw new Error(String(reply.status));
          setLink(refused ? "bad_key" : "live");
          wait = 1000;
          let rest = "";
          const reader = reply.body.pipeThrough(new TextDecoderStream()).getReader();
          for (;;) {
            const { done, value } = await reader.read();
            if (done) break;
            clearTimeout(timer);
            timer = setTimeout(() => quiet.abort(), SILENCE_MS);
            const blocks = (rest + value).split("\n\n");
            rest = blocks.pop() ?? "";
            const changed = blocks
              .filter((block) => block.startsWith("event: call\n"))
              .map((block) => JSON.parse(block.slice(block.indexOf("data: ") + 6)) as Call);
            if (changed.length) {
              setCalls((before) => {
                const after = new Map(before);
                for (const call of changed) after.set(call.id, call);
                return after;
              });
            }
          }
        } catch {
          // Se vuelve a intentar abajo.
        } finally {
          clearTimeout(timer);
        }
        if (signal.aborted) return;
        setLink("lost");
        await new Promise((resolve) => setTimeout(resolve, wait));
        wait = Math.min(wait * 2, 15_000);
      }
    }

    start();
    window.addEventListener("hashchange", start);
    return () => {
      stop.abort();
      window.removeEventListener("hashchange", start);
    };
  }, []);

  const newest = [...calls.values()].sort((a, b) => b.started_at.localeCompare(a.started_at));
  return { calls: newest, link };
}
