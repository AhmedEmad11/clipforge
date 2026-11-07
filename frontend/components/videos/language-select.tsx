"use client";

import { Select } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { LANGUAGE_LABELS, type SourceLanguage } from "@/lib/language";

/** Spoken-language select (FR-TRN-06). The language is chosen, never auto-detected. */
export function LanguageSelect({
  idPrefix = "language",
  value,
  onChange,
  disabled,
}: {
  idPrefix?: string;
  value: SourceLanguage;
  onChange: (value: SourceLanguage) => void;
  disabled?: boolean;
}) {
  return (
    <div className="space-y-1.5">
      <Label htmlFor={`${idPrefix}-select`}>Spoken language</Label>
      <Select
        id={`${idPrefix}-select`}
        value={value}
        disabled={disabled}
        aria-describedby={`${idPrefix}-help`}
        onChange={(e) => onChange(e.target.value as SourceLanguage)}
      >
        {(Object.keys(LANGUAGE_LABELS) as SourceLanguage[]).map((k) => (
          <option key={k} value={k}>
            {LANGUAGE_LABELS[k]}
          </option>
        ))}
      </Select>
      <p id={`${idPrefix}-help`} className="text-muted-foreground text-xs">
        Used for the transcript. It is not detected automatically.
      </p>
    </div>
  );
}
