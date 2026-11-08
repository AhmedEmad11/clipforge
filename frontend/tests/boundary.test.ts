import { describe, expect, it } from "vitest";

import type { ContextWord } from "@/lib/api/clips";
import {
  endsSentence,
  formatClock,
  nextSentenceEnd,
  parseTime,
  prevSentenceEnd,
  snapEndToTime,
  validateBoundaries,
} from "@/lib/boundary";

const w = (idx: number, start_s: number, end_s: number, text: string): ContextWord => ({
  idx,
  start_s,
  end_s,
  text,
  in_clip: false,
});
const words = [w(0, 1, 1.9, "Go"), w(1, 2, 2.9, "now."), w(2, 3, 3.9, "Really?"), w(3, 4, 4.9, "yes")];

describe("boundary helpers (FR-REV-03)", () => {
  it("detects sentence ends", () => {
    expect(endsSentence("gym.")).toBe(true);
    expect(endsSentence("what?")).toBe(true);
    expect(endsSentence('"stop!"')).toBe(true);
    expect(endsSentence("gym,")).toBe(false);
    expect(endsSentence("gym")).toBe(false);
  });

  it("parses seconds and m:ss.s", () => {
    expect(parseTime("320.5")).toBe(320.5);
    expect(parseTime("5:20.5")).toBe(320.5);
    expect(parseTime(" 1:05:20 ")).toBe(3920);
    expect(parseTime("5:75")).toBeNull();
    expect(parseTime("abc")).toBeNull();
    expect(parseTime("")).toBeNull();
    expect(parseTime("-3")).toBeNull();
    expect(parseTime("1:2:3:4")).toBeNull();
  });

  it("formats clock times", () => {
    expect(formatClock(320)).toBe("5:20.0");
    expect(formatClock(5.04)).toBe("0:05.0");
    expect(formatClock(3920.5)).toBe("1:05:20.5");
  });

  it("validates boundaries", () => {
    expect(validateBoundaries({ start: 10, end: 30, durationS: 600 })).toBeNull();
    expect(validateBoundaries({ start: 10, end: 10.5, durationS: 600 })).toMatch(/at least 1 s/);
    expect(validateBoundaries({ start: 10, end: 601, durationS: 600 })).toMatch(/within the video/);
    expect(validateBoundaries({ start: -1, end: 30, durationS: 600 })).toMatch(/0 or later/);
  });

  it("finds the next and previous full stop", () => {
    expect(nextSentenceEnd(words, 2.9)?.text).toBe("Really?");
    expect(nextSentenceEnd(words, 1.9)?.text).toBe("now.");
    expect(nextSentenceEnd(words, 3.9)).toBeNull();
    expect(prevSentenceEnd(words, 4.9)?.text).toBe("Really?");
    expect(prevSentenceEnd(words, 3.9)?.text).toBe("now.");
    expect(prevSentenceEnd(words, 2.9)).toBeNull();
  });

  it("snaps a time to the end of the word being spoken", () => {
    expect(snapEndToTime(words, 2.5)).toBe(2.9);
    expect(snapEndToTime(words, 3.95)).toBe(3.9);
    expect(snapEndToTime(words, 0.2)).toBe(0.2);
  });
});
