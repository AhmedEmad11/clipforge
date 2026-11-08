import type { ClipVersion, RecutRequest } from "@/lib/api/clips";

/** Editable fields of the re-cut form. */
export interface RecutForm {
  startS: number;
  endS: number;
  layout: ClipVersion["layout"];
  captionStyle: string;
  hookText: string;
  /** Replacement caption text; empty means "use the transcript". */
  captionText: string;
  /** Seconds into the clip; null keeps the default. */
  thumbnailTimeS: number | null;
}

const EPS = 0.0005;

export function captionTextOf(v: Pick<ClipVersion, "caption_overrides">): string {
  const t = v.caption_overrides?.["full_text"];
  return typeof t === "string" ? t : "";
}

export function formFromVersion(v: ClipVersion): RecutForm {
  return {
    startS: v.start_s,
    endS: v.end_s,
    layout: v.layout,
    captionStyle: v.caption_style,
    hookText: v.hook_text ?? "",
    captionText: captionTextOf(v),
    thumbnailTimeS: v.thumbnail_time_s,
  };
}

/** Only what differs from the base version; the API copies the rest from it. */
export function buildRecutRequest(base: ClipVersion, form: RecutForm): RecutRequest {
  const req: RecutRequest = {};
  if (Math.abs(form.startS - base.start_s) > EPS) req.start_s = form.startS;
  if (Math.abs(form.endS - base.end_s) > EPS) req.end_s = form.endS;
  if (form.layout !== base.layout) req.layout = form.layout;
  if (form.captionStyle !== base.caption_style) req.caption_style = form.captionStyle;
  if (form.hookText !== (base.hook_text ?? "")) req.hook_text = form.hookText;
  const text = form.captionText.trim();
  if (text !== captionTextOf(base).trim()) {
    req.caption_overrides = text ? { full_text: text } : {};
  }
  if (form.thumbnailTimeS != null && form.thumbnailTimeS !== base.thumbnail_time_s) {
    req.thumbnail_time_s = form.thumbnailTimeS;
  }
  return req;
}

export function validateRecut(form: RecutForm, minS = 1): string | null {
  if (!(form.startS >= 0)) return "The start must be 0 or later.";
  if (form.endS - form.startS < minS) return `The clip must be at least ${minS} second long.`;
  if (form.thumbnailTimeS != null && form.thumbnailTimeS > form.endS - form.startS) {
    return "The thumbnail time must be inside the clip.";
  }
  return null;
}

export function isEmptyRequest(req: RecutRequest): boolean {
  return Object.keys(req).length === 0;
}
