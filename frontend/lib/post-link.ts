import { URL_MAX_LENGTH } from "@/lib/validation";

/** Client-side check of a post link; the API validates again (FR-LOG-04). Never fetched. */
export function validatePostUrl(value: string): string | null {
  const v = value.trim();
  if (!v) return "Enter the link to the post.";
  if (v.length > URL_MAX_LENGTH) return `The link is longer than ${URL_MAX_LENGTH} characters.`;
  if (/\s/.test(v)) return "The link cannot contain spaces.";
  let parsed: URL;
  try {
    parsed = new URL(v);
  } catch {
    return "Enter a valid link starting with http:// or https://.";
  }
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    return "Only http:// and https:// links are supported.";
  }
  if (parsed.username || parsed.password) return "The link cannot contain a username or password.";
  return null;
}

export function todayIso(now: Date = new Date()): string {
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, "0");
  const d = String(now.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

export function validatePostedDate(value: string): string | null {
  if (!value) return null; // the API defaults to now
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value) || Number.isNaN(new Date(`${value}T00:00:00Z`).getTime())) {
    return "Enter the date as YYYY-MM-DD.";
  }
  return null;
}

/** Date part of an API timestamp, for a date input. */
export function dateOnly(iso: string): string {
  return iso.slice(0, 10);
}
