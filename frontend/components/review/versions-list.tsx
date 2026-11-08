"use client";

import { RenderBadge } from "@/components/clips/render-status";
import { Button } from "@/components/ui/button";
import type { ClipVersion } from "@/lib/api/clips";
import { formatDuration } from "@/lib/format";

interface Props {
  versions: ClipVersion[];
  viewingId: string | null;
  onView: (id: string) => void;
  onDelete: (v: ClipVersion) => void;
  onRetry: (id: string) => void;
  deletingId: string | null;
}

export function VersionsList({ versions, viewingId, onView, onDelete, onRetry, deletingId }: Props) {
  const sorted = [...versions].sort((a, b) => b.version - a.version);
  return (
    <section aria-label="Versions" className="space-y-2">
      <h4 className="text-sm font-medium">Versions</h4>
      <ul className="space-y-1.5">
        {sorted.map((v) => (
          <li key={v.id} className="flex flex-wrap items-center gap-2 rounded-md border p-2 text-sm">
            <span className="font-medium">v{v.version}</span>
            <RenderBadge status={v.render_status} />
            <span className="text-muted-foreground text-xs tabular-nums">
              {formatDuration(v.start_s)}–{formatDuration(v.end_s)}
            </span>
            <span className="ml-auto flex gap-1">
              {v.render_status === "done" && (
                <Button
                  size="sm"
                  variant="outline"
                  aria-pressed={viewingId === v.id}
                  aria-label={`View version ${v.version}`}
                  onClick={() => onView(v.id)}
                >
                  {viewingId === v.id ? "Viewing" : "View"}
                </Button>
              )}
              {v.render_status === "failed" && (
                <Button size="sm" variant="outline" onClick={() => onRetry(v.id)}>
                  Retry
                </Button>
              )}
              <Button
                size="sm"
                variant="ghost"
                aria-label={`Delete version ${v.version}`}
                disabled={sorted.length <= 1 || deletingId === v.id}
                onClick={() => onDelete(v)}
              >
                Delete
              </Button>
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}
