"use client";

import { Select, Textarea } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { PERMISSION_LABELS } from "@/components/videos/status-badge";
import type { PermissionType } from "@/lib/api/sources";
import { NOTE_MAX_LENGTH } from "@/lib/validation";

/** Permission type select and required note (FR-SRC-03), shared by the add dialog and the inbox. */
export function PermissionFields({
  idPrefix = "permission",
  type,
  note,
  onTypeChange,
  onNoteChange,
  onNoteBlur,
  error,
  disabled,
  campaignName = null,
}: {
  idPrefix?: string;
  type: PermissionType;
  note: string;
  onTypeChange: (value: PermissionType) => void;
  onNoteChange: (value: string) => void;
  onNoteBlur?: () => void;
  error?: string;
  disabled?: boolean;
  /** Name of the picked campaign: the note becomes optional and defaults to it. */
  campaignName?: string | null;
}) {
  return (
    <>
      <div className="space-y-1.5">
        <Label htmlFor={`${idPrefix}-type`}>Permission type</Label>
        <Select
          id={`${idPrefix}-type`}
          value={type}
          disabled={disabled}
          onChange={(e) => onTypeChange(e.target.value as PermissionType)}
        >
          {(Object.keys(PERMISSION_LABELS) as PermissionType[]).map((k) => (
            <option key={k} value={k}>
              {PERMISSION_LABELS[k]}
            </option>
          ))}
        </Select>
      </div>

      <div className="space-y-1.5">
        <Label htmlFor={`${idPrefix}-note`}>Permission note{campaignName ? " (optional)" : ""}</Label>
        <Textarea
          id={`${idPrefix}-note`}
          value={note}
          maxLength={NOTE_MAX_LENGTH}
          placeholder={campaignName ?? undefined}
          disabled={disabled}
          aria-invalid={!!error}
          aria-describedby={`${idPrefix}-note-help`}
          onChange={(e) => onNoteChange(e.target.value)}
          onBlur={onNoteBlur}
        />
        <p id={`${idPrefix}-note-help`} className="text-muted-foreground flex justify-between text-xs">
          <span>
            {campaignName ? `Left empty, the note is "${campaignName}"` : "e.g. campaign name or link"}
          </span>
          <span>
            {note.length}/{NOTE_MAX_LENGTH}
          </span>
        </p>
        {error && (
          <p role="alert" className="text-destructive text-sm">
            {error}
          </p>
        )}
      </div>
    </>
  );
}
