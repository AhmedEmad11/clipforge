import type { components } from "@/lib/api/schema";

export type Checklist = components["schemas"]["Checklist"];
export type ManualCheckItem = components["schemas"]["ManualCheckItem"];
export type WatermarkSettings = components["schemas"]["WatermarkSettingsOut"];
export type WatermarkPosition = WatermarkSettings["position"];

export const WATERMARK_POSITIONS: { value: WatermarkPosition; label: string }[] = [
  { value: "top_left", label: "Top left" },
  { value: "top_center", label: "Top center" },
  { value: "top_right", label: "Top right" },
  { value: "bottom_left", label: "Bottom left" },
  { value: "bottom_center", label: "Bottom center" },
  { value: "bottom_right", label: "Bottom right" },
];

export const DEFAULT_WATERMARK: WatermarkSettings = {
  position: "bottom_right",
  width_pct: 20,
  opacity: 0.85,
  margin_px: 40,
};

/** The rendered frame the watermark is placed on (backend OUTPUT_WIDTH x OUTPUT_HEIGHT). */
export const FRAME_WIDTH = 1080;
export const FRAME_HEIGHT = 1920;

export interface WatermarkPlacement {
  /** CSS width as a percent of the frame width (even pixel width, like the renderer). */
  widthPct: number;
  left?: string;
  right?: string;
  top?: string;
  bottom?: string;
  transform?: string;
  opacity: number;
}

const pct = (n: number) => `${Number(n.toFixed(4))}%`;

/**
 * Where the renderer puts the watermark, as CSS percentages so it scales with any preview size.
 * Mirrors `core/watermark.py`: width is width_pct of 1080 rounded to an even pixel count, the margin
 * is in pixels of the 1080x1920 frame (so it is scaled against the width for left/right and the
 * height for top/bottom), and the centered positions use (W-w)/2.
 */
export function watermarkPlacement(s: WatermarkSettings): WatermarkPlacement {
  const widthPx = Math.max(2, Math.round((FRAME_WIDTH * s.width_pct) / 100 / 2) * 2);
  const out: WatermarkPlacement = { widthPct: (widthPx / FRAME_WIDTH) * 100, opacity: s.opacity };
  const mx = pct((s.margin_px / FRAME_WIDTH) * 100);
  const my = pct((s.margin_px / FRAME_HEIGHT) * 100);
  if (s.position.endsWith("left")) out.left = mx;
  else if (s.position.endsWith("right")) out.right = mx;
  else {
    out.left = "50%";
    out.transform = "translateX(-50%)";
  }
  if (s.position.startsWith("top")) out.top = my;
  else out.bottom = my;
  return out;
}

/** Alpha above this counts as visible; the same threshold as the renderer (core/watermark.py). */
export const ALPHA_THRESHOLD = 8;

export interface TrimBox {
  x: number;
  y: number;
  w: number;
  h: number;
}

/**
 * Bounding box of the visible (alpha > threshold) pixels of RGBA image data, or null when the image
 * is fully transparent. Mirrors `alpha_bbox` in `core/watermark.py`, so the preview trims the same
 * transparent padding the renderer does.
 */
export function alphaBBox(
  img: { data: ArrayLike<number>; width: number; height: number },
  threshold = ALPHA_THRESHOLD,
): TrimBox | null {
  const { data, width, height } = img;
  let minX = width;
  let minY = height;
  let maxX = -1;
  let maxY = -1;
  for (let y = 0; y < height; y++) {
    const row = y * width * 4;
    for (let x = 0; x < width; x++) {
      if (data[row + x * 4 + 3] > threshold) {
        if (x < minX) minX = x;
        if (x > maxX) maxX = x;
        if (y < minY) minY = y;
        maxY = y;
      }
    }
  }
  if (maxX < 0) return null;
  return { x: minX, y: minY, w: maxX - minX + 1, h: maxY - minY + 1 };
}

// ---- checklist editor state

export interface ChecklistForm {
  minS: string;
  maxS: string;
  watermarkRequired: boolean;
  captionsRequired: boolean;
  /** One banned word or phrase per line. */
  phrasesText: string;
  checks: ManualCheckItem[];
}

export function checklistToForm(c: Checklist): ChecklistForm {
  return {
    minS: c.min_s != null ? String(c.min_s) : "",
    maxS: c.max_s != null ? String(c.max_s) : "",
    watermarkRequired: c.watermark_required,
    captionsRequired: c.captions_required,
    phrasesText: (c.banned_phrases ?? []).join("\n"),
    checks: (c.manual_checks ?? []).map((m) => ({ ...m })),
  };
}

export function parsePhrases(text: string): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const raw of text.split("\n")) {
    const p = raw.trim();
    if (p && !seen.has(p.toLowerCase())) {
      seen.add(p.toLowerCase());
      out.push(p);
    }
  }
  return out;
}

/** Smallest unused `check-N` id: stable for the life of the check, so ticks keep their meaning. */
export function newCheckId(existing: { id: string }[]): string {
  const used = new Set(existing.map((c) => c.id));
  let n = 1;
  while (used.has(`check-${n}`)) n += 1;
  return `check-${n}`;
}

export interface ChecklistErrors {
  minS?: string;
  maxS?: string;
  checks?: string;
}

function parseSeconds(value: string, label: string): { value: number | null; error?: string } {
  const v = value.trim();
  if (!v) return { value: null };
  const n = Number(v);
  if (!Number.isFinite(n) || n <= 0 || n > 3600) {
    return { value: null, error: `${label} must be a number of seconds between 1 and 3600, or empty.` };
  }
  return { value: n };
}

export function validateChecklistForm(f: ChecklistForm): ChecklistErrors {
  const errors: ChecklistErrors = {};
  const min = parseSeconds(f.minS, "Minimum length");
  const max = parseSeconds(f.maxS, "Maximum length");
  if (min.error) errors.minS = min.error;
  if (max.error) errors.maxS = max.error;
  if (min.value != null && max.value != null && min.value > max.value) {
    errors.maxS = "Maximum length must not be smaller than the minimum.";
  }
  if (f.checks.some((c) => !c.label.trim())) errors.checks = "Give every manual check a label or remove it.";
  return errors;
}

export function formToChecklist(f: ChecklistForm): Checklist {
  return {
    min_s: parseSeconds(f.minS, "").value,
    max_s: parseSeconds(f.maxS, "").value,
    watermark_required: f.watermarkRequired,
    captions_required: f.captionsRequired,
    banned_phrases: parsePhrases(f.phrasesText),
    manual_checks: f.checks.map((c) => ({ id: c.id, label: c.label.trim() })),
  };
}

export function isChecklistEmpty(c: Checklist): boolean {
  return (
    c.min_s == null &&
    c.max_s == null &&
    !c.watermark_required &&
    !c.captions_required &&
    (c.banned_phrases ?? []).length === 0 &&
    (c.manual_checks ?? []).length === 0
  );
}

/** Is the manual check rule id (`manual:<id>`) and its id. */
export function manualCheckId(rule: string): string | null {
  return rule.startsWith("manual:") ? rule.slice("manual:".length) : null;
}

export const CAMPAIGN_STATUS_LABELS = { active: "Active", ended: "Ended" } as const;
