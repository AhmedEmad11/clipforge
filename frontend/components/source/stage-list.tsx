"use client";

import { StatusBadge, stageLabel } from "@/components/videos/status-badge";
import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import type { StageRun } from "@/lib/api/sources";
import { formatDateTime, formatPercent } from "@/lib/format";

interface StageListProps {
  stages: StageRun[];
  onRetry: (stage: string) => void;
  retrying?: string | null;
}

export function StageList({ stages, onRetry, retrying = null }: StageListProps) {
  if (stages.length === 0) {
    return <p className="text-muted-foreground text-sm">No pipeline stages have started yet.</p>;
  }
  return (
    <ol className="space-y-3" aria-label="Pipeline stages">
      {stages.map((s) => {
        const label = stageLabel(s.stage);
        const canRetry = s.status !== "done";
        return (
          <li key={s.stage} data-testid={`stage-${s.stage}`} className="space-y-2 rounded-md border p-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <span className="font-medium">{label}</span>
                <StatusBadge kind="stage" status={s.status} />
              </div>
              {canRetry && (
                <Button
                  size="sm"
                  variant={s.status === "failed" ? "default" : "outline"}
                  aria-label={`Retry stage ${label}`}
                  disabled={retrying === s.stage}
                  onClick={() => onRetry(s.stage)}
                >
                  {retrying === s.stage ? "Retrying..." : "Retry stage"}
                </Button>
              )}
            </div>

            {s.status === "running" && s.progress != null && (
              <div className="flex items-center gap-2">
                <Progress value={s.progress * 100} label={`${label} progress`} />
                <span className="text-muted-foreground w-10 text-right text-xs">
                  {formatPercent(s.progress)}
                </span>
              </div>
            )}

            <dl className="text-muted-foreground flex flex-wrap gap-x-6 gap-y-1 text-xs">
              <div className="flex gap-1">
                <dt>Attempts:</dt>
                <dd>
                  {s.attempts} of {s.max_attempts}
                </dd>
              </div>
              <div className="flex gap-1">
                <dt>Started:</dt>
                <dd>{formatDateTime(s.started_at)}</dd>
              </div>
              <div className="flex gap-1">
                <dt>Finished:</dt>
                <dd>{formatDateTime(s.finished_at)}</dd>
              </div>
            </dl>

            {s.status === "failed" && s.error && (
              <p
                role="alert"
                className="border-destructive/50 bg-destructive/10 text-destructive rounded-md border p-2 text-sm"
              >
                {s.error.startsWith(`${label} failed`) ? (
                  s.error
                ) : (
                  <>
                    <strong>{label} failed:</strong> {s.error}
                  </>
                )}
              </p>
            )}
          </li>
        );
      })}
    </ol>
  );
}
