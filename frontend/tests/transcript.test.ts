import { describe, expect, it } from "vitest";

import { findActiveWord, findMatches, formatTimestamp, prepareTranscript } from "@/lib/transcript";

const starts = [1, 2, 5];
const ends = [1.5, 2.5, 5.5];

describe("findActiveWord", () => {
  it("returns -1 before the first word", () => {
    expect(findActiveWord(starts, ends, 0)).toBe(-1);
    expect(findActiveWord(starts, ends, 0.99)).toBe(-1);
  });
  it("finds the word at its start and inside it", () => {
    expect(findActiveWord(starts, ends, 1)).toBe(0);
    expect(findActiveWord(starts, ends, 2.2)).toBe(1);
  });
  it("keeps a word active in a short gap, then none in a long one", () => {
    expect(findActiveWord(starts, ends, 1.8)).toBe(0);
    expect(findActiveWord(starts, ends, 4)).toBe(-1);
  });
  it("handles after the last word and empty input", () => {
    expect(findActiveWord(starts, ends, 5.7)).toBe(2);
    expect(findActiveWord(starts, ends, 60)).toBe(-1);
    expect(findActiveWord([], [], 3)).toBe(-1);
  });
});

describe("formatTimestamp", () => {
  it("formats m:ss and h:mm:ss", () => {
    expect(formatTimestamp(0)).toBe("0:00");
    expect(formatTimestamp(65.9)).toBe("1:05");
    expect(formatTimestamp(3600)).toBe("1:00:00");
    expect(formatTimestamp(3725)).toBe("1:02:05");
    expect(formatTimestamp(-4)).toBe("0:00");
  });
});

describe("findMatches", () => {
  const norm = ["hello", "world", "hello", "there"];
  it("finds single words ignoring case and punctuation", () => {
    expect(findMatches(norm, "Hello,")).toEqual([
      { start: 0, length: 1 },
      { start: 2, length: 1 },
    ]);
  });
  it("matches phrases over consecutive words", () => {
    expect(findMatches(norm, "world hello")).toEqual([{ start: 1, length: 2 }]);
  });
  it("finds Arabic text regardless of diacritics and alef or yaa forms (FR-TRN-06)", () => {
    const arabic = prepareTranscript({
      segments: [
        {
          idx: 0,
          start_s: 0,
          end_s: 2,
          text: "",
          speaker: null,
          words: [
            { idx: 0, start_s: 0, end_s: 1, text: " أَهْلاً", prob: 1 },
            { idx: 1, start_s: 1, end_s: 2, text: " بكم،", prob: 1 },
            { idx: 2, start_s: 2, end_s: 3, text: " hello", prob: 1 },
          ],
        },
      ],
    }).norm;
    expect(findMatches(arabic, "اهلا")).toEqual([{ start: 0, length: 1 }]);
    expect(findMatches(arabic, "بكم")).toEqual([{ start: 1, length: 1 }]);
    expect(findMatches(arabic, "أهلا بكم")).toEqual([{ start: 0, length: 2 }]);
    expect(findMatches(arabic, "hello")).toEqual([{ start: 2, length: 1 }]);
  });
  it("returns nothing for empty or unmatched queries", () => {
    expect(findMatches(norm, "  ")).toEqual([]);
    expect(findMatches(norm, "zzz")).toEqual([]);
  });
});

describe("prepareTranscript", () => {
  it("falls back to the segment text when a segment has no words", () => {
    const p = prepareTranscript({
      segments: [{ idx: 0, start_s: 3, end_s: 4, text: " Hi there ", speaker: null, words: [] }],
    });
    expect(p.words).toHaveLength(1);
    expect(p.words[0]).toMatchObject({ text: "Hi there", start: 3 });
  });
});
