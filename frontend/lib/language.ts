import type { components } from "@/lib/api/schema";

export type SourceLanguage = components["schemas"]["SourceLanguage"];

export const LANGUAGE_LABELS: Record<SourceLanguage, string> = {
  en: "English",
  ar: "Arabic",
};

export const DEFAULT_LANGUAGE: SourceLanguage = "en";

export function isRtl(language: string | null | undefined): boolean {
  return language === "ar";
}
