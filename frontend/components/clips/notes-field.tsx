"use client";

import { useEffect, useRef, useState } from "react";

import { Textarea } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { patchClip } from "@/lib/api/clips";
import { describeApiError } from "@/lib/api/errors";
import { cn } from "@/lib/utils";

export const NOTES_DEBOUNCE_MS = 700;

type SaveState = "idle" | "saving" | "saved" | "error";

interface Props {
  clipId: string;
  initial: string | null;
  label?: string;
  rows?: number;
  className?: string;
  onSaved?: (notes: string | null) => void;
}

/** Notes box that saves itself shortly after typing stops and again on blur (FR-LOG-02). */
export function NotesField({ clipId, initial, label = "Notes", rows = 3, className, onSaved }: Props) {
  const [value, setValue] = useState(initial ?? "");
  const [state, setState] = useState<SaveState>("idle");
  const [error, setError] = useState<string | null>(null);
  const saved = useRef(initial ?? "");
  const latest = useRef(value);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const onSavedRef = useRef(onSaved);
  const id = `notes-${clipId}`;

  useEffect(() => {
    onSavedRef.current = onSaved;
  });

  const save = async () => {
    if (timer.current) clearTimeout(timer.current);
    timer.current = null;
    const text = latest.current;
    if (text === saved.current) return;
    setState("saving");
    try {
      const out = await patchClip(clipId, { notes: text.trim() ? text : null });
      saved.current = text;
      setError(null);
      setState("saved");
      onSavedRef.current?.(out.notes);
    } catch (err) {
      setState("error");
      setError(describeApiError("Saving the notes", err) + " Your text is still here; edit it to try again.");
    }
  };
  const saveRef = useRef(save);
  useEffect(() => {
    saveRef.current = save;
  });

  // Flush a pending save when the field goes away (next clip, closed row).
  useEffect(() => {
    return () => {
      if (timer.current) void saveRef.current();
    };
  }, []);

  return (
    <div className={cn("space-y-1", className)}>
      <div className="flex items-center justify-between">
        <Label htmlFor={id}>{label}</Label>
        <span className="text-muted-foreground text-xs" aria-live="polite" data-testid="notes-state">
          {state === "saving" ? "Saving..." : state === "saved" ? "Saved" : ""}
        </span>
      </div>
      <Textarea
        id={id}
        rows={rows}
        value={value}
        onChange={(e) => {
          setValue(e.target.value);
          latest.current = e.target.value;
          if (timer.current) clearTimeout(timer.current);
          timer.current = setTimeout(() => void save(), NOTES_DEBOUNCE_MS);
        }}
        onBlur={() => void save()}
      />
      {error && (
        <p role="alert" className="text-destructive text-sm">
          {error}
        </p>
      )}
    </div>
  );
}
