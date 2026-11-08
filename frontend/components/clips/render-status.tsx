"use client";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import { RENDER_LABELS, type ClipVersion } from "@/lib/api/clips";
import { formatPercent } from "@/lib/format";

type Variant = React.ComponentProps<typeof Badge>["variant"];
const VARIANT: Record<ClipVersion["render_status"], Variant> = {
  queued: "outline",
  running: "secondary",
  done: "success",
  failed: "destructive",
};

export function RenderBadge({ status }: { status: ClipVersion["render_status"] }) {
  return <Badge variant={VARIANT[status]}>{RENDER_LABELS[status]}</Badge>;
}

interface RenderStatusProps {
  version: Pick<ClipVersion, "render_status" | "progress" | "error" | "id">;
  onRetry?: (versionId: string) => void;
  retrying?: boolean;
}

/** Render progress or the failure with what to do next (NFR-U2). Renders nothing when done. */
export function RenderStatus({ version, onRetry, retrying }: RenderStatusProps) {
  if (version.render_status === "done") return null;
  if (version.render_status === "failed") {
    return (
      <div role="alert" className="text-destructive space-y-1 text-sm">
        <p>
          Render failed{version.error ? `: ${version.error}` : "."} Try Retry render; if it fails again, check
          the worker logs with `make logs`.
        </p>
        {onRetry && (
          <Button size="sm" variant="outline" disabled={retrying} onClick={() => onRetry(version.id)}>
            {retrying ? "Retrying..." : "Retry render"}
          </Button>
        )}
      </div>
    );
  }
  const running = version.render_status === "running";
  return (
    <div className="space-y-1" role="status">
      <p className="text-muted-foreground text-sm">
        {running ? "Rendering clip..." : "Waiting in the render queue."}
      </p>
      {running && version.progress != null && (
        <div className="flex items-center gap-2">
          <Progress value={version.progress * 100} label="Render progress" />
          <span className="text-muted-foreground w-10 text-right text-xs">
            {formatPercent(version.progress)}
          </span>
        </div>
      )}
    </div>
  );
}
