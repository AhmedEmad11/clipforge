import { describe, expect, it } from "vitest";

import {
  checklistToForm,
  DEFAULT_WATERMARK,
  formToChecklist,
  newCheckId,
  parsePhrases,
  validateChecklistForm,
  watermarkPlacement,
} from "@/lib/campaigns";

describe("watermarkPlacement (mirrors core/watermark.py)", () => {
  it("places bottom_right with the margin scaled against the 1080x1920 frame", () => {
    const p = watermarkPlacement({ position: "bottom_right", width_pct: 20, opacity: 0.85, margin_px: 40 });
    expect(p.widthPct).toBeCloseTo(20, 5); // 216 px of 1080
    expect(p.right).toBe("3.7037%"); // 40 / 1080
    expect(p.bottom).toBe("2.0833%"); // 40 / 1920
    expect(p.left).toBeUndefined();
    expect(p.top).toBeUndefined();
    expect(p.opacity).toBe(0.85);
  });

  it("uses top and left for top_left", () => {
    const p = watermarkPlacement({ ...DEFAULT_WATERMARK, position: "top_left", margin_px: 0 });
    expect(p.left).toBe("0%");
    expect(p.top).toBe("0%");
  });

  it("centers horizontally for the center positions", () => {
    const p = watermarkPlacement({ ...DEFAULT_WATERMARK, position: "top_center" });
    expect(p.left).toBe("50%");
    expect(p.transform).toBe("translateX(-50%)");
    expect(p.top).toBeDefined();
    expect(p.bottom).toBeUndefined();
  });

  it("rounds the width to an even pixel count like the renderer", () => {
    // 15% of 1080 = 162 px (even); 17% = 183.6 -> 184 px
    expect(watermarkPlacement({ ...DEFAULT_WATERMARK, width_pct: 17 }).widthPct).toBeCloseTo(
      (184 / 1080) * 100,
      5,
    );
    expect(watermarkPlacement({ ...DEFAULT_WATERMARK, width_pct: 1 }).widthPct).toBeCloseTo(
      (10 / 1080) * 100,
      5,
    );
  });
});

describe("checklist form helpers", () => {
  it("round-trips a checklist", () => {
    const c = {
      min_s: 20,
      max_s: 60,
      watermark_required: true,
      captions_required: false,
      banned_phrases: ["foo", "bar baz"],
      manual_checks: [{ id: "a", label: "No logos" }],
    };
    expect(formToChecklist(checklistToForm(c))).toEqual(c);
  });

  it("parses phrases one per line, dropping blanks and repeats", () => {
    expect(parsePhrases("Foo\n\n foo \nbar baz\n")).toEqual(["Foo", "bar baz"]);
  });

  it("gives new manual checks unused ids", () => {
    expect(newCheckId([])).toBe("check-1");
    expect(newCheckId([{ id: "check-1" }, { id: "check-3" }])).toBe("check-2");
  });

  it("validates limits and labels", () => {
    const base = checklistToForm({ watermark_required: false, captions_required: false });
    expect(validateChecklistForm(base)).toEqual({});
    expect(validateChecklistForm({ ...base, minS: "abc" }).minS).toMatch(/seconds/);
    expect(validateChecklistForm({ ...base, minS: "30", maxS: "20" }).maxS).toMatch(/smaller/);
    expect(validateChecklistForm({ ...base, checks: [{ id: "check-1", label: " " }] }).checks).toMatch(
      /label/,
    );
  });
});
