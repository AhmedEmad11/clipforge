import type { ContextWord } from "@/lib/api/clips";
import { roundMs } from "@/lib/trim";

const EPS = 0.005;

/** Shortest clip the re-cut form accepts, in seconds. */
export const MIN_CLIP_S = 1;

/** True when the word closes a sentence (. ? ! optionally followed by quotes or brackets). */
export function endsSentence(text: string): boolean {
  return /[.?!]["'”’)\]]*$/.test(text.trim());
}

/** "5:20.5" for 320.5 (and "1:05:20.5" past an hour). `decimals` digits, trailing zeros kept. */
export function formatClock(seconds: number, decimals = 1): string {
  const factor = 10 ** decimals;
  const total = Math.round(Math.max(0, seconds) * factor) / factor;
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total - h * 3600 - m * 60;
  const sec = s.toFixed(decimals).padStart(decimals ? decimals + 3 : 2, "0");
  return h > 0 ? `${h}:${String(m).padStart(2, "0")}:${sec}` : `${m}:${sec}`;
}

/** Same as formatClock but without trailing zeros, for editable fields. */
export function formatClockTrim(seconds: number): string {
  return formatClock(seconds, 3).replace(/\.?0+$/, "");
}

/** Parse "320.5", "5:20.5" or "1:05:20.5" into seconds; null when it is not a time. */
export function parseTime(input: string): number | null {
  const text = input.trim();
  if (!text) return null;
  const parts = text.split(":");
  if (parts.length > 3) return null;
  let total = 0;
  for (let i = 0; i < parts.length; i++) {
    const p = parts[i];
    const last = i === parts.length - 1;
    if (!(last ? /^\d+(\.\d+)?$|^\.\d+$/ : /^\d+$/).test(p)) return null;
    if (i > 0 && !last && Number(p) >= 60) return null;
    total = total * 60 + Number(p);
  }
  if (parts.length > 1 && Number(parts[parts.length - 1]) >= 60) return null;
  return Number.isFinite(total) ? roundMs(total) : null;
}

export interface BoundaryLimits {
  start: number;
  end: number;
  durationS: number | null;
}

/** Message for an invalid start/end pair, or null when it can be used. */
export function validateBoundaries({ start, end, durationS }: BoundaryLimits): string | null {
  if (!(start >= 0)) return "The start must be 0 or later.";
  if (durationS != null && end > durationS + EPS) {
    return `The end must be within the video (${formatClock(durationS)}).`;
  }
  if (end - start < MIN_CLIP_S - EPS) return `The end must be at least ${MIN_CLIP_S} s after the start.`;
  return null;
}

/** First word ending a sentence after `end`, or null. */
export function nextSentenceEnd(words: ContextWord[], end: number): ContextWord | null {
  return words.find((w) => w.end_s > end + EPS && endsSentence(w.text)) ?? null;
}

/** Last word ending a sentence before `end`, or null. */
export function prevSentenceEnd(words: ContextWord[], end: number, minEnd = 0): ContextWord | null {
  for (let i = words.length - 1; i >= 0; i--) {
    const w = words[i];
    if (w.end_s < end - EPS && w.end_s > minEnd && endsSentence(w.text)) return w;
  }
  return null;
}

/** End of the word being spoken at `t` (or the last word that started before it). */
export function snapEndToTime(words: ContextWord[], t: number): number {
  let best: ContextWord | null = null;
  for (const w of words) {
    if (w.start_s <= t + EPS) best = w;
    else break;
  }
  return best ? roundMs(best.end_s) : roundMs(t);
}

/** Words within `before` s before and `after` s after the point `t`. */
export function wordsAround(words: ContextWord[], t: number, before: number, after: number): ContextWord[] {
  return words.filter((w) => w.end_s >= t - before && w.start_s <= t + after);
}
