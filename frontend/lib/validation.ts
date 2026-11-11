export const MAX_UPLOAD_BYTES = 10 * 1024 ** 3;
export const ALLOWED_EXTENSIONS = ["mp4", "mov", "mkv", "webm"] as const;
export const NOTE_MAX_LENGTH = 500;
export const URL_MAX_LENGTH = 2048;

export function fileExtension(name: string): string {
  const i = name.lastIndexOf(".");
  return i < 0 ? "" : name.slice(i + 1).toLowerCase();
}

export function validateFile(file: { name: string; size: number } | null): string | null {
  if (!file) return "Choose a video file.";
  if (!(ALLOWED_EXTENSIONS as readonly string[]).includes(fileExtension(file.name))) {
    return `Unsupported file type. Use ${ALLOWED_EXTENSIONS.join(", ")}.`;
  }
  if (file.size <= 0) return "The file is empty.";
  if (file.size > MAX_UPLOAD_BYTES) return "The file is larger than the 10 GB limit.";
  return null;
}

export function validateUrl(value: string): string | null {
  const v = value.trim();
  if (!v) return "Enter a video URL.";
  if (v.length > URL_MAX_LENGTH) return `The URL is longer than ${URL_MAX_LENGTH} characters.`;
  let parsed: URL;
  try {
    parsed = new URL(v);
  } catch {
    return "Enter a valid URL starting with http:// or https://.";
  }
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    return "Only http:// and https:// URLs are supported.";
  }
  return null;
}

/** The note is required, except that a video in a campaign defaults to the campaign name (FR-CMP-04). */
export function validateNote(value: string, hasCampaign = false): string | null {
  if (!value.trim()) return hasCampaign ? null : "Permission note is required.";
  if (value.length > NOTE_MAX_LENGTH) return `Permission note must be at most ${NOTE_MAX_LENGTH} characters.`;
  return null;
}

export interface AddVideoInput {
  mode: "upload" | "url";
  file: { name: string; size: number } | null;
  url: string;
  note: string;
  /** A campaign is picked, so the note may stay empty. */
  hasCampaign?: boolean;
}

export interface AddVideoErrors {
  file?: string;
  url?: string;
  note?: string;
}

export function validateAddVideo(input: AddVideoInput): AddVideoErrors {
  const errors: AddVideoErrors = {};
  if (input.mode === "upload") {
    const e = validateFile(input.file);
    if (e) errors.file = e;
  } else {
    const e = validateUrl(input.url);
    if (e) errors.url = e;
  }
  const n = validateNote(input.note, input.hasCampaign);
  if (n) errors.note = n;
  return errors;
}
