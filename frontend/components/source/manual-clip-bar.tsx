"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { clipKeys, createManualClip } from "@/lib/api/clips";
import { describeApiError } from "@/lib/api/errors";
import { formatTimestamp } from "@/lib/transcript";

interface ManualClipBarProps {
  sourceId: string;
  startS: number;
  endS: number;
  pending: boolean;
  onPreview: () => void;
  onClear: () => void;
  onCreated: () => void;
}

/** Appears when a word range is selected in the transcript (FR-REV-07). */
export function ManualClipBar({
  sourceId,
  startS,
  endS,
  pending,
  onPreview,
  onClear,
  onCreated,
}: ManualClipBarProps) {
  const queryClient = useQueryClient();
  const [title, setTitle] = useState("");
  const [error, setError] = useState<string | null>(null);
  const duration = endS - startS;

  const create = useMutation({
    mutationFn: () =>
      createManualClip(sourceId, {
        start_s: startS,
        end_s: endS,
        title: title.trim() || undefined,
      }),
    onSuccess: () => {
      setError(null);
      setTitle("");
      queryClient.invalidateQueries({ queryKey: clipKeys.bySource(sourceId) });
      queryClient.invalidateQueries({ queryKey: clipKeys.all });
      toast.success("Clip created. It will appear under Candidates once rendered.");
      onCreated();
    },
    onError: (err) => setError(describeApiError("Creating the clip", err)),
  });

  return (
    <div
      role="group"
      aria-label="Create clip from selection"
      className="bg-muted/50 space-y-2 rounded-md border p-3"
    >
      <p className="text-sm" aria-live="polite" data-testid="selection-summary">
        {pending
          ? "Click the last word of the clip."
          : `Selected ${formatTimestamp(startS)}–${formatTimestamp(endS)} (${duration.toFixed(1)} s)`}
      </p>
      <div className="flex flex-wrap items-center gap-2">
        <Input
          aria-label="Clip title (optional)"
          placeholder="Title (optional)"
          className="max-w-64"
          value={title}
          maxLength={120}
          onChange={(e) => setTitle(e.target.value)}
        />
        <Button
          size="sm"
          disabled={pending || duration < 1 || create.isPending}
          onClick={() => create.mutate()}
        >
          {create.isPending ? "Creating..." : "Create clip from selection"}
        </Button>
        <Button size="sm" variant="outline" disabled={pending} onClick={onPreview}>
          Preview selection
        </Button>
        <Button size="sm" variant="ghost" onClick={onClear}>
          Clear
        </Button>
      </div>
      {!pending && duration < 1 && (
        <p className="text-muted-foreground text-xs">Clips must be at least 1 second long.</p>
      )}
      {error && (
        <p role="alert" className="text-destructive text-sm">
          {error}
        </p>
      )}
    </div>
  );
}
