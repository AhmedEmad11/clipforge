import type { Transcript } from "@/lib/api/sources";

export interface PreparedSegment {
  idx: number;
  start: number;
  /** Index of the segment's first word in the flat word list. */
  first: number;
  count: number;
}

export interface PreparedWord {
  text: string;
  start: number;
  end: number;
  prob: number | null;
  seg: number;
}

export interface PreparedTranscript {
  segments: PreparedSegment[];
  words: PreparedWord[];
  /** Word start times, ascending; used for binary search. */
  starts: Float64Array;
  ends: Float64Array;
  /** Lowercased, punctuation-free text per word, for searching. */
  norm: string[];
}

export const LOW_CONFIDENCE = 0.5;
/** A word stays "current" this long after it ends (covers short pauses between words). */
export const GAP_GRACE_S = 0.6;

/**
 * Lowercase and strip everything but letters and digits. Arabic is also folded so a search
 * typed without diacritics or with a different alef/yaa form still matches: harakat and marks
 * are not letters (dropped above), tatweel is removed, alef variants become bare alef, and
 * alef maqsura becomes yaa.
 */
export function normalizeText(s: string): string {
  return s
    .toLowerCase()
    .replace(/[\u0622\u0623\u0625\u0671]/g, "\u0627")
    .replace(/\u0649/g, "\u064A")
    .replace(/[^\p{L}\p{N}]+/gu, "")
    .replace(/\u0640/g, "");
}

/**
 * Flatten segments into one word list. A segment without word timings becomes a single
 * "word" holding the whole segment text so it is still clickable and searchable.
 */
export function prepareTranscript(t: Pick<Transcript, "segments">): PreparedTranscript {
  const segments: PreparedSegment[] = [];
  const words: PreparedWord[] = [];
  t.segments.forEach((seg, si) => {
    const first = words.length;
    if (seg.words.length === 0) {
      const text = seg.text.trim();
      if (text) words.push({ text, start: seg.start_s, end: seg.end_s, prob: null, seg: si });
    } else {
      for (const w of seg.words) {
        const text = w.text.trim();
        if (!text) continue;
        words.push({ text, start: w.start_s, end: w.end_s, prob: w.prob, seg: si });
      }
    }
    segments.push({ idx: seg.idx, start: seg.start_s, first, count: words.length - first });
  });
  return {
    segments,
    words,
    starts: Float64Array.from(words, (w) => w.start),
    ends: Float64Array.from(words, (w) => w.end),
    norm: words.map((w) => normalizeText(w.text)),
  };
}

/**
 * Index of the word being spoken at time `t`, or -1.
 * Binary search for the last word starting at or before `t`; it stays active through the
 * pause that follows it for up to `grace` seconds, after which nothing is active.
 */
export function findActiveWord(
  starts: ArrayLike<number>,
  ends: ArrayLike<number>,
  t: number,
  grace: number = GAP_GRACE_S,
): number {
  let lo = 0;
  let hi = starts.length - 1;
  let found = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (starts[mid] <= t) {
      found = mid;
      lo = mid + 1;
    } else {
      hi = mid - 1;
    }
  }
  if (found < 0) return -1;
  return t <= ends[found] + grace ? found : -1;
}

/** `m:ss`, or `h:mm:ss` from one hour up. */
export function formatTimestamp(seconds: number): string {
  const total = Math.max(0, Math.floor(Number.isFinite(seconds) ? seconds : 0));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  const ss = String(s).padStart(2, "0");
  return h > 0 ? `${h}:${String(m).padStart(2, "0")}:${ss}` : `${m}:${ss}`;
}

export interface TranscriptMatch {
  /** First matching word index. */
  start: number;
  /** Number of consecutive words in the match. */
  length: number;
}

/**
 * Find the query among words. Matching ignores case and punctuation; a multi-word query
 * matches consecutive words, and each query token may match part of a word.
 */
export function findMatches(norm: readonly string[], query: string): TranscriptMatch[] {
  const tokens = query.split(/\s+/).map(normalizeText).filter(Boolean);
  if (tokens.length === 0) return [];
  const out: TranscriptMatch[] = [];
  for (let i = 0; i + tokens.length <= norm.length; i++) {
    let ok = true;
    for (let k = 0; k < tokens.length; k++) {
      if (!norm[i + k].includes(tokens[k])) {
        ok = false;
        break;
      }
    }
    if (ok) out.push({ start: i, length: tokens.length });
  }
  return out;
}
