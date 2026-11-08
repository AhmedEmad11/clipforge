import { describe, expect, it } from "vitest";

import { zipUrl, downloadUrl, type ContextWord } from "@/lib/api/clips";
import { validatePostedDate, validatePostUrl, todayIso } from "@/lib/post-link";
import { buildRecutRequest, formFromVersion, isEmptyRequest, validateRecut } from "@/lib/recut";
import { reviewActionFor } from "@/lib/shortcuts";
import { markInClip, stepEndByWord, stepSeconds, stepStartByWord } from "@/lib/trim";

import { version } from "./fixtures-clips";

const words: ContextWord[] = [
  { idx: 0, start_s: 8, end_s: 8.9, text: "a", in_clip: false },
  { idx: 1, start_s: 9, end_s: 9.9, text: "b", in_clip: false },
  { idx: 2, start_s: 10, end_s: 10.9, text: "c", in_clip: true },
  { idx: 3, start_s: 11, end_s: 11.9, text: "d", in_clip: true },
];

describe("trim (FR-REV-03)", () => {
  it("steps the start by one word either way", () => {
    expect(stepStartByWord(words, 10, -1)).toBe(9);
    expect(stepStartByWord(words, 10, 1)).toBe(11);
    expect(stepStartByWord(words, 8, -1)).toBe(8);
  });
  it("steps the end by one word and snaps from between words", () => {
    expect(stepEndByWord(words, 10.9, 1)).toBe(11.9);
    expect(stepEndByWord(words, 10.9, -1)).toBe(9.9);
    expect(stepEndByWord(words, 10.95, -1)).toBe(10.9);
  });
  it("steps by 0.1 s with rounding and clamping", () => {
    expect(stepSeconds(10.2, 0.1, 0, 100)).toBe(10.3);
    expect(stepSeconds(0.05, -0.1, 0, 100)).toBe(0);
  });
  it("marks words inside the edited range", () => {
    expect(markInClip(words, 9, 10.9).map((w) => w.in_clip)).toEqual([false, true, true, false]);
  });
});

describe("re-cut payload (FR-REV-04)", () => {
  const base = version();
  it("is empty when nothing changed", () => {
    expect(isEmptyRequest(buildRecutRequest(base, formFromVersion(base)))).toBe(true);
  });
  it("contains only changed fields", () => {
    const f = {
      ...formFromVersion(base),
      startS: 10.5,
      layout: "fit_blur" as const,
      hookText: "New",
      captionText: "Hi",
    };
    expect(buildRecutRequest(base, f)).toEqual({
      start_s: 10.5,
      layout: "fit_blur",
      hook_text: "New",
      caption_overrides: { full_text: "Hi" },
    });
  });
  it("clears caption overrides with an empty object", () => {
    const b = version({ caption_overrides: { full_text: "x" } });
    expect(buildRecutRequest(b, { ...formFromVersion(b), captionText: "" })).toEqual({
      caption_overrides: {},
    });
  });
  it("validates length", () => {
    expect(validateRecut({ ...formFromVersion(base), endS: 10.5 })).toMatch(/at least/);
    expect(validateRecut(formFromVersion(base))).toBeNull();
  });
});

describe("post links (FR-LOG-04)", () => {
  it("accepts http and https only", () => {
    expect(validatePostUrl("https://tiktok.com/@a/video/1")).toBeNull();
    expect(validatePostUrl("http://x.test/a")).toBeNull();
    expect(validatePostUrl("ftp://x.test")).toMatch(/http/);
    expect(validatePostUrl("javascript:alert(1)")).toMatch(/http/);
    expect(validatePostUrl("nope")).toMatch(/valid/);
    expect(validatePostUrl("  ")).toMatch(/Enter/);
    expect(validatePostUrl("https://u:p@x.test")).toMatch(/username/);
  });
  it("validates dates and defaults to today", () => {
    expect(validatePostedDate("2026-11-08")).toBeNull();
    expect(validatePostedDate("08/11/2026")).toMatch(/YYYY/);
    expect(todayIso(new Date(2026, 10, 8))).toBe("2026-11-08");
  });
});

describe("download URLs (FR-REV-08)", () => {
  it("builds single and ZIP links", () => {
    expect(downloadUrl("c1", "v2")).toMatch(/\/api\/clips\/c1\/download\?version_id=v2$/);
    expect(zipUrl({ sourceId: "s1" })).toMatch(/download\.zip\?source_id=s1&status=kept$/);
    expect(zipUrl({ clipIds: ["a", "b"] })).toMatch(/download\.zip\?clip_id=a&clip_id=b$/);
  });
});

describe("shortcuts (FR-REV-06)", () => {
  const ev = (key: string, target: EventTarget | null = document.body, mods = {}) =>
    reviewActionFor({ key, target, ctrlKey: false, metaKey: false, altKey: false, ...mods });
  it("maps keys to actions", () => {
    expect(ev("k")).toBe("keep");
    expect(ev("K")).toBe("keep");
    expect(ev("r")).toBe("reject");
    expect(ev("j")).toBe("next");
    expect(ev("ArrowRight")).toBe("next");
    expect(ev("ArrowUp")).toBe("prev");
    expect(ev("ArrowLeft")).toBe("prev");
    expect(ev(" ")).toBe("toggle-play");
    expect(ev("e")).toBe("edit");
  });
  it("ignores typing targets, modifiers and focused buttons for Space", () => {
    expect(ev("k", document.createElement("input"))).toBeNull();
    expect(ev("k", document.createElement("textarea"))).toBeNull();
    expect(ev("k", document.createElement("select"))).toBeNull();
    expect(ev("k", document.body, { ctrlKey: true })).toBeNull();
    expect(ev(" ", document.createElement("button"))).toBeNull();
    expect(ev("k", document.createElement("button"))).toBe("keep");
  });
});
