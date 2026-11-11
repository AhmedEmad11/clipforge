"use client";

import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/input";
import { OVERRIDE_REASON_MAX, type RuleResult } from "@/lib/api/clips";

/** The reason must have text and fit the API limit (FR-CMP-10). */
export function validateOverrideReason(value: string): string | null {
  if (!value.trim()) return "Write why you keep this clip although a check fails.";
  if (value.trim().length > OVERRIDE_REASON_MAX) {
    return `The reason must be at most ${OVERRIDE_REASON_MAX} characters.`;
  }
  return null;
}

function OverrideForm({
  failed,
  pending,
  error,
  onCancel,
  onSubmit,
}: {
  failed: RuleResult[];
  pending: boolean;
  error: string | null;
  onCancel: () => void;
  onSubmit: (reason: string) => void;
}) {
  const [reason, setReason] = useState("");
  const [touched, setTouched] = useState(false);
  const problem = validateOverrideReason(reason);
  return (
    <form
      className="space-y-4"
      noValidate
      onSubmit={(e) => {
        e.preventDefault();
        setTouched(true);
        if (!problem && !pending) onSubmit(reason.trim());
      }}
    >
      <ul aria-label="Failed rules" className="space-y-1.5">
        {failed.map((r) => (
          <li key={r.rule} className="rounded-md border border-red-500/50 bg-red-500/10 px-2 py-1 text-sm">
            <strong>{r.label}:</strong> {r.reason}
          </li>
        ))}
      </ul>
      <div className="space-y-1">
        <Label htmlFor="override-reason">Reason (required)</Label>
        <Textarea
          id="override-reason"
          rows={3}
          value={reason}
          maxLength={OVERRIDE_REASON_MAX}
          aria-invalid={touched && !!problem}
          autoFocus
          onChange={(e) => setReason(e.target.value)}
          onBlur={() => setTouched(true)}
        />
        <p className="text-muted-foreground flex justify-between text-xs">
          <span>Saved on this version and shown in the Log.</span>
          <span>
            {reason.length}/{OVERRIDE_REASON_MAX}
          </span>
        </p>
        {touched && problem && (
          <p role="alert" className="text-destructive text-sm">
            {problem}
          </p>
        )}
      </div>
      {error && (
        <p role="alert" className="text-destructive text-sm">
          {error}
        </p>
      )}
      <div className="flex justify-end gap-2">
        <Button type="button" variant="outline" onClick={onCancel} disabled={pending}>
          Cancel
        </Button>
        <Button type="submit" disabled={pending}>
          {pending ? "Keeping..." : "Keep anyway"}
        </Button>
      </div>
    </form>
  );
}

/** Asks for a reason when Keep is blocked by campaign checks (FR-CMP-10). */
export function OverrideDialog({
  open,
  clipTitle,
  failed,
  pending,
  error,
  onCancel,
  onSubmit,
}: {
  open: boolean;
  clipTitle: string;
  failed: RuleResult[];
  pending: boolean;
  error: string | null;
  onCancel: () => void;
  onSubmit: (reason: string) => void;
}) {
  return (
    <Dialog
      open={open}
      onOpenChange={(o) => !o && !pending && onCancel()}
      dismissible={!pending}
      title="Campaign rules not met"
      description={`"${clipTitle}" fails the checks below. Fix it and re-cut, tick the manual checks, or keep it anyway with a reason.`}
    >
      <OverrideForm failed={failed} pending={pending} error={error} onCancel={onCancel} onSubmit={onSubmit} />
    </Dialog>
  );
}
