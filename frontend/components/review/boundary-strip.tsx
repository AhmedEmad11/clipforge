"use client";

import { useEffect, useRef } from "react";

import type { ContextWord } from "@/lib/api/clips";
import { endsSentence, formatClock, wordsAround } from "@/lib/boundary";
import { cn } from "@/lib/utils";

const EPS = 0.005;

interface Props {
  kind: "start" | "end";
  words: ContextWord[];
  /** Pending start and end of the clip. */
  startS: number;
  endS: number;
  /** Seconds shown on each side of the boundary. */
  before: number;
  after: number;
  onPick: (seconds: number) => void;
}

/** Clickable words around a clip boundary: pick one to move the boundary to it. */
export function BoundaryStrip({ kind, words, startS, endS, before, after, onPick }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const point = kind === "end" ? endS : startS;
  const shown = wordsAround(words, point, before, after);
  // Keep the selected boundary word visible inside the scrolling box (without scrolling the page).
  useEffect(() => {
    const c = box.current;
    const sel = c?.querySelector<HTMLElement>("[aria-pressed=true]");
    if (c && sel) c.scrollTop = sel.offsetTop - c.clientHeight / 2;
  }, [point, shown.length]);
  if (shown.length === 0) return null;
  const label = kind === "end" ? "End after" : "Start at";
  return (
    <div
      ref={box}
      role="group"
      aria-label={kind === "end" ? "Pick the end word" : "Pick the start word"}
      className="relative max-h-40 overflow-y-auto rounded-md border p-2 text-sm leading-8"
    >
      {shown.map((w) => {
        const inClip = w.start_s >= startS - EPS && w.end_s <= endS + EPS;
        const selected = kind === "end" ? Math.abs(w.end_s - endS) < EPS : Math.abs(w.start_s - startS) < EPS;
        const sentenceEnd = endsSentence(w.text);
        const at = formatClock(kind === "end" ? w.end_s : w.start_s);
        return (
          <button
            key={w.idx}
            type="button"
            aria-pressed={selected}
            aria-label={`${label}: '${w.text}' at ${at}`}
            data-in-clip={inClip}
            data-sentence-end={sentenceEnd}
            title={`${at}${sentenceEnd ? " · sentence end" : ""}`}
            onClick={() => onPick(kind === "end" ? w.end_s : w.start_s)}
            className={cn(
              "focus-visible:ring-ring mr-0.5 inline-flex items-center rounded px-1 align-baseline focus-visible:ring-2 focus-visible:outline-none",
              "hover:bg-accent",
              inClip ? "text-foreground" : "text-muted-foreground opacity-60",
              sentenceEnd && "font-bold",
              selected && "bg-primary text-primary-foreground hover:bg-primary opacity-100",
            )}
          >
            {w.text}
            {sentenceEnd && (
              <span aria-hidden className="ml-0.5 text-[10px] text-amber-500">
                ■
              </span>
            )}
          </button>
        );
      })}
    </div>
  );
}
