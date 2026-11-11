import { describe, expect, it } from "vitest";

import {
  alphaBBox,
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

describe("alphaBBox (mirrors alpha_bbox in core/watermark.py)", () => {
  function rgba(w: number, h: number, rect?: [number, number, number, number], alpha = 255) {
    const data = new Uint8ClampedArray(w * h * 4);
    if (rect) {
      const [rx, ry, rw, rh] = rect;
      for (let y = ry; y < ry + rh; y++) for (let x = rx; x < rx + rw; x++) data[(y * w + x) * 4 + 3] = alpha;
    }
    return { data, width: w, height: h };
  }

  it("finds the visible logo inside transparent padding", () => {
    expect(alphaBBox(rgba(50, 30, [5, 20, 20, 7]))).toEqual({ x: 5, y: 20, w: 20, h: 7 });
    expect(alphaBBox(rgba(10, 10, [3, 4, 1, 1]))).toEqual({ x: 3, y: 4, w: 1, h: 1 });
  });

  it("returns the full image when it has no padding and null when it is empty", () => {
    expect(alphaBBox(rgba(10, 8, [0, 0, 10, 8]))).toEqual({ x: 0, y: 0, w: 10, h: 8 });
    expect(alphaBBox(rgba(10, 10))).toBeNull();
  });

  it("ignores alpha at or below the threshold", () => {
    expect(alphaBBox(rgba(10, 10, [0, 0, 10, 10], 8))).toBeNull();
    expect(alphaBBox(rgba(10, 10, [2, 2, 3, 3], 9))).toEqual({ x: 2, y: 2, w: 3, h: 3 });
  });
});
