"use client";

import { useId, useState } from "react";

import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { formatClockTrim, parseTime } from "@/lib/boundary";

interface Props {
  label: string;
  value: number;
  /** Message for a parsed value that is not allowed, or null. */
  check: (seconds: number) => string | null;
  onCommit: (seconds: number) => void;
}

/** Exact time field: seconds (320.5) or m:ss.s (5:20.5). Applies on Enter or blur. */
export function TimeInput({ label, value, check, onCommit }: Props) {
  const id = useId();
  const [draft, setDraft] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const commit = () => {
    if (draft === null) return;
    const parsed = parseTime(draft);
    if (parsed === null) {
      setError("Enter seconds like 320.5 or minutes like 5:20.5.");
      return;
    }
    const problem = check(parsed);
    if (problem) {
      setError(problem);
      return;
    }
    setError(null);
    setDraft(null);
    onCommit(parsed);
  };

  return (
    <div className="space-y-1">
      <Label htmlFor={id}>{label}</Label>
      <Input
        id={id}
        inputMode="decimal"
        autoComplete="off"
        className="w-32 font-mono"
        value={draft ?? formatClockTrim(value)}
        aria-invalid={error ? true : undefined}
        aria-describedby={error ? `${id}-err` : undefined}
        onChange={(e) => {
          setDraft(e.target.value);
          setError(null);
        }}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === "Enter") {
            e.preventDefault();
            commit();
          } else if (e.key === "Escape") {
            setDraft(null);
            setError(null);
          }
        }}
      />
      {error && (
        <p id={`${id}-err`} role="alert" className="text-destructive text-xs">
          {error}
        </p>
      )}
    </div>
  );
}
