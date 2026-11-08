"use client";

import Link from "next/link";

import { ClipPlayer } from "@/components/clips/clip-player";
import { ClipStatusBadge } from "@/components/clips/clip-status-badge";
import { RenderStatus } from "@/components/clips/render-status";
import { clipTitle, mediaHref, type ClipOut } from "@/lib/api/clips";
import { formatDuration } from "@/lib/format";

interface CandidateClipProps {
  clip: ClipOut;
  onRetry: (versionId: string) => void;
  retryingId: string | null;
}

/** Compact rendered clip of a candidate: thumbnail, lazy 9:16 player, render state. */
export function CandidateClip({ clip, onRetry, retryingId }: CandidateClipProps) {
  const v = clip.current_version;
  if (!v) {
    return <p className="text-muted-foreground text-xs">No render yet.</p>;
  }
  const ready = v.render_status === "done" && v.video_url;
  return (
    <div className="w-32 space-y-1.5" data-testid={`clip-${clip.id}`}>
      {ready ? (
        <ClipPlayer
          lazy
          src={mediaHref(v.video_url)!}
          poster={mediaHref(v.thumbnail_url)}
          label={`Clip preview: ${clipTitle(clip)}`}
        />
      ) : (
        <div className="bg-muted aspect-[9/16] rounded-md" aria-hidden />
      )}
      <RenderStatus version={v} onRetry={onRetry} retrying={retryingId === v.id} />
      <div className="flex flex-wrap items-center gap-1 text-xs">
        <ClipStatusBadge status={clip.status} />
        {v.duration_s != null && (
          <span className="text-muted-foreground tabular-nums">{formatDuration(v.duration_s)}</span>
        )}
      </div>
      <Link href={`/review?clip=${clip.id}`} className="text-xs underline">
        Open in Review
      </Link>
    </div>
  );
}
