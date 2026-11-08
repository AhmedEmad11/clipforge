import type { ContextWord } from "@/lib/api/clips";

const EPS = 0.005;

export function roundMs(x: number): number {
  return Math.round(x * 1000) / 1000;
}

/** Move a boundary by a number of seconds, clamped to [min, max]. */
export function stepSeconds(value: number, delta: number, min: number, max: number): number {
  return roundMs(Math.min(max, Math.max(min, value + delta)));
}

/** Index of the word whose start is closest to `t`. */
function nearestStart(words: ContextWord[], t: number): number {
  let best = 0;
  words.forEach((w, i) => {
    if (Math.abs(w.start_s - t) < Math.abs(words[best].start_s - t)) best = i;
  });
  return best;
}

function nearestEnd(words: ContextWord[], t: number): number {
  let best = 0;
  words.forEach((w, i) => {
    if (Math.abs(w.end_s - t) < Math.abs(words[best].end_s - t)) best = i;
  });
  return best;
}

/**
 * Step the start by one word. When the start sits on a word start, move to the previous or
 * next word start; when it sits between words, snap to the nearest word in that direction.
 * Returns the unchanged value if there is no word to move to.
 */
export function stepStartByWord(words: ContextWord[], start: number, dir: -1 | 1): number {
  if (words.length === 0) return start;
  const i = nearestStart(words, start);
  const onWord = Math.abs(words[i].start_s - start) < EPS;
  let target = i;
  if (onWord) target = i + dir;
  else target = dir < 0 ? (words[i].start_s < start ? i : i - 1) : words[i].start_s > start ? i : i + 1;
  if (target < 0 || target >= words.length) return start;
  return roundMs(words[target].start_s);
}

export function stepEndByWord(words: ContextWord[], end: number, dir: -1 | 1): number {
  if (words.length === 0) return end;
  const i = nearestEnd(words, end);
  const onWord = Math.abs(words[i].end_s - end) < EPS;
  let target = i;
  if (onWord) target = i + dir;
  else target = dir < 0 ? (words[i].end_s < end ? i : i - 1) : words[i].end_s > end ? i : i + 1;
  if (target < 0 || target >= words.length) return end;
  return roundMs(words[target].end_s);
}

/** Words that fall inside the (edited) range, for the preview line. */
export function markInClip(words: ContextWord[], start: number, end: number): ContextWord[] {
  return words.map((w) => ({
    ...w,
    in_clip: w.start_s >= start - EPS && w.end_s <= end + EPS,
  }));
}
