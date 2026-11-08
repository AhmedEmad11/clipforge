import type { SettingItem } from "@/lib/api/settings";

export type Draft = unknown;

export const GROUPS = [
  { id: "llm", title: "LLM", blurb: "The local model that finds highlights and writes hooks." },
  { id: "transcription", title: "Transcription", blurb: "Speech-to-text models and language." },
  { id: "highlights", title: "Highlights", blurb: "How many candidates to find and how long they are." },
  { id: "scoring", title: "Scoring", blurb: "How candidates are ranked and de-duplicated." },
  { id: "rendering", title: "Rendering", blurb: "Captions, layout and automatic rendering." },
] as const;

export function isNumeric(kind: string): boolean {
  return kind === "int" || kind === "float";
}

/** Convert a server value into the value a form control edits (numbers become strings). */
export function toDraft(item: SettingItem): Draft {
  if (isNumeric(item.kind)) return String(item.value);
  if (item.kind === "styles") return [...((item.value as string[]) ?? [])];
  return item.value;
}

/** Convert a draft back to an API value. Returns an error string when it cannot be sent. */
export function fromDraft(item: SettingItem, draft: Draft): { value?: unknown; error?: string } {
  if (isNumeric(item.kind)) {
    const text = String(draft).trim();
    const n = Number(text);
    if (text === "" || !Number.isFinite(n)) return { error: "Enter a number." };
    if (item.kind === "int" && !Number.isInteger(n)) return { error: "Enter a whole number." };
    return { value: n };
  }
  if (item.kind === "styles") {
    const list = draft as string[];
    if (list.length === 0) return { error: "Keep at least one caption style enabled." };
    return { value: list };
  }
  if (typeof draft === "string") return { value: draft.trim() };
  return { value: draft };
}

function same(a: unknown, b: unknown): boolean {
  return JSON.stringify(a) === JSON.stringify(b);
}

export interface Changes {
  values: Record<string, unknown>;
  errors: Record<string, string>;
}

/** Only the keys whose edited value differs from the saved one, plus local conversion errors. */
export function collectChanges(items: SettingItem[], drafts: Record<string, Draft>): Changes {
  const values: Record<string, unknown> = {};
  const errors: Record<string, string> = {};
  for (const item of items) {
    if (!(item.key in drafts)) continue;
    const { value, error } = fromDraft(item, drafts[item.key]);
    if (error) {
      // An untouched field never blocks saving.
      if (!same(drafts[item.key], toDraft(item))) errors[item.key] = error;
      continue;
    }
    if (!same(value, item.value)) values[item.key] = value;
  }
  return { values, errors };
}

export function formatDefault(item: SettingItem): string {
  const v = item.default;
  if (Array.isArray(v)) return v.join(", ");
  if (typeof v === "boolean") return v ? "on" : "off";
  return String(v);
}

export function stepFor(item: SettingItem): string {
  if (item.kind === "int") return "1";
  const span = (item.maximum ?? 100) - (item.minimum ?? 0);
  return span <= 1.5 ? "0.01" : span <= 20 ? "0.1" : "1";
}
