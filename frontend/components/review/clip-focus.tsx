"use client";

import { ClipPlayer } from "@/components/clips/clip-player";
import { ClipStatusBadge } from "@/components/clips/clip-status-badge";
import { NotesField } from "@/components/clips/notes-field";
import { RenderStatus } from "@/components/clips/render-status";
import { EditPanel } from "@/components/review/edit-panel";
import { RulesPanel } from "@/components/review/rules-panel";
import { VersionsList } from "@/components/review/versions-list";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  clipTitle,
  downloadUrl,
  isRenderActive,
  latestVersion,
  mediaHref,
  type ClipDetail,
  type ClipVersion,
  type RecutRequest,
} from "@/lib/api/clips";
import { formatDuration } from "@/lib/format";
import { cn } from "@/lib/utils";

interface Props {
  clip: ClipDetail;
  sourceName: string | null;
  hook: string | null;
  reason: string | null;
  viewVersionId: string | null;
  onViewVersion: (id: string | null) => void;
  videoRef: React.RefObject<HTMLVideoElement | null>;
  rejectReason: string;
  onRejectReason: (v: string) => void;
  onKeep: () => void;
  onReject: () => void;
  deciding: boolean;
  editOpen: boolean;
  onToggleEdit: () => void;
  onAdjustEnd: () => void;
  focusEnd: boolean;
  onFocusEndHandled: () => void;
  recutting: boolean;
  recutError: string | null;
  onRecut: (req: RecutRequest) => void;
  onRetryVersion: (id: string) => void;
  retryingVersionId: string | null;
  onDeleteVersion: (v: ClipVersion) => void;
  deletingVersionId: string | null;
  outputError: string | null;
}

function OutputState({ clip, error }: { clip: ClipDetail; error: string | null }) {
  if (error) {
    return (
      <p role="alert" className="text-destructive text-sm">
        Copying to the output folder failed: {error} The status was saved; mark the clip as kept again to
        retry once the folder is writable.
      </p>
    );
  }
  if (clip.output_state === "copied") {
    return (
      <Badge variant="success" title={clip.output_path ?? undefined}>
        Copied to output folder{clip.output_path ? `: ${clip.output_path}` : ""}
      </Badge>
    );
  }
  if (clip.output_state === "pending") {
    return <Badge variant="outline">Output copy pending: waiting for the render to finish</Badge>;
  }
  return null;
}

export function ClipFocus(p: Props) {
  const { clip } = p;
  const latest = latestVersion(clip);
  const shown: ClipVersion | null =
    clip.versions.find((v) => v.id === p.viewVersionId) ?? clip.current_version ?? latest;
  const newerRendering = latest && latest.id !== shown?.id && isRenderActive(latest) ? latest : null;
  const failedLatest = latest && latest.render_status === "failed" ? latest : null;
  const ready = !!shown && shown.render_status === "done" && !!shown.video_url;
  const warnings = shown?.warnings ?? [];

  return (
    <div className="grid gap-6 xl:grid-cols-[minmax(0,22rem)_minmax(0,1fr)]">
      <div className="space-y-3">
        {ready && shown ? (
          <ClipPlayer
            autoPlay
            videoRef={p.videoRef}
            src={mediaHref(shown.video_url)!}
            poster={mediaHref(shown.thumbnail_url)}
            label={`Clip player: ${clipTitle(clip)}, version ${shown.version}`}
            className="mx-auto max-h-[75vh] w-auto max-w-full"
          />
        ) : (
          <div className="bg-muted mx-auto flex aspect-[9/16] max-h-[60vh] items-center justify-center rounded-md p-4 text-center text-sm">
            {shown ? (
              <RenderStatus
                version={shown}
                onRetry={p.onRetryVersion}
                retrying={p.retryingVersionId === shown.id}
              />
            ) : (
              <span className="text-muted-foreground">No render yet.</span>
            )}
          </div>
        )}
        {clip.versions.length > 1 && (
          <div className="flex flex-wrap items-center gap-2">
            <Label htmlFor="version-picker">Version</Label>
            <select
              id="version-picker"
              className="border-input bg-background h-8 rounded-md border px-2 text-sm"
              value={shown?.id ?? ""}
              onChange={(e) => p.onViewVersion(e.target.value)}
            >
              {[...clip.versions]
                .sort((a, b) => b.version - a.version)
                .map((v) => (
                  <option key={v.id} value={v.id} disabled={v.render_status !== "done"}>
                    v{v.version} {v.render_status === "done" ? "" : `(${v.render_status})`}
                  </option>
                ))}
            </select>
          </div>
        )}
        {newerRendering && (
          <div className="rounded-md border p-2">
            <p className="text-sm font-medium">Version {newerRendering.version} is being made</p>
            <RenderStatus version={newerRendering} />
          </div>
        )}
        {failedLatest && failedLatest.id !== shown?.id && (
          <RenderStatus
            version={failedLatest}
            onRetry={p.onRetryVersion}
            retrying={p.retryingVersionId === failedLatest.id}
          />
        )}
      </div>

      <div className="min-w-0 space-y-4">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-xl font-semibold tracking-tight break-words">{clipTitle(clip)}</h2>
            <ClipStatusBadge status={clip.status} />
            {clip.origin === "manual" && <Badge variant="outline">Manual</Badge>}
            {clip.campaign_name && <Badge variant="outline">Campaign: {clip.campaign_name}</Badge>}
          </div>
          <p className="text-muted-foreground text-sm">
            {p.sourceName ? `${p.sourceName} · ` : ""}
            {clip.score != null && (
              <>
                score <strong className="text-foreground">{Math.round(clip.score)}</strong> ·{" "}
              </>
            )}
            {shown?.duration_s != null && formatDuration(shown.duration_s)}
            {shown ? ` · v${shown.version}` : ""}
          </p>
          {p.hook && <blockquote className="text-sm italic">&ldquo;{p.hook}&rdquo;</blockquote>}
          {p.reason && <p className="text-muted-foreground text-sm">{p.reason}</p>}
        </div>

        {warnings.length > 0 && (
          <ul aria-label="Render warnings" className="space-y-1">
            {warnings.map((w, i) => (
              <li key={i} className="rounded-md border border-amber-500/60 bg-amber-500/10 px-2 py-1 text-sm">
                <strong>Warning:</strong> {w.message}
              </li>
            ))}
          </ul>
        )}

        <div className="space-y-2">
          <div className="flex flex-wrap items-center gap-2">
            <Button
              onClick={p.onKeep}
              disabled={p.deciding}
              aria-keyshortcuts="K"
              className="bg-emerald-600 text-white hover:bg-emerald-600/90"
            >
              Keep <kbd className="ml-1 text-xs opacity-80">K</kbd>
            </Button>
            <Button variant="destructive" onClick={p.onReject} disabled={p.deciding} aria-keyshortcuts="R">
              Reject <kbd className="ml-1 text-xs opacity-80">R</kbd>
            </Button>
            <Button
              variant={p.editOpen ? "default" : "outline"}
              aria-pressed={p.editOpen}
              aria-keyshortcuts="E"
              onClick={p.onToggleEdit}
            >
              Edit <kbd className="ml-1 text-xs opacity-80">E</kbd>
            </Button>
            <Button variant="outline" aria-keyshortcuts="A" onClick={p.onAdjustEnd}>
              Adjust end <kbd className="ml-1 text-xs opacity-80">A</kbd>
            </Button>
            {ready && shown && (
              <a
                href={downloadUrl(clip.id, shown.id)}
                download
                className={cn(buttonVariants({ variant: "outline" }))}
              >
                Download MP4
              </a>
            )}
          </div>
          <div className="flex max-w-md flex-col gap-1">
            <Label htmlFor="reject-reason" className="text-xs">
              Reject reason (optional)
            </Label>
            <Input
              id="reject-reason"
              value={p.rejectReason}
              maxLength={200}
              placeholder="e.g. weak ending"
              onChange={(e) => p.onRejectReason(e.target.value)}
            />
          </div>
          {clip.status === "rejected" && clip.reject_reason && (
            <p className="text-sm">
              <strong>Rejected:</strong> {clip.reject_reason}
            </p>
          )}
          <OutputState clip={clip} error={p.outputError ?? clip.output_error ?? null} />
        </div>

        {clip.campaign_id && clip.campaign_name && (
          <RulesPanel
            key={`${clip.id}-${shown?.id ?? ""}`}
            clipId={clip.id}
            campaignId={clip.campaign_id}
            campaignName={clip.campaign_name}
            version={shown}
          />
        )}

        <NotesField key={clip.id} clipId={clip.id} initial={clip.notes} />

        {p.editOpen && latest && (
          <section aria-label="Edit panel" className="space-y-4 rounded-md border p-4">
            <h3 className="font-medium">Edit and re-cut</h3>
            <EditPanel
              key={latest.id}
              clipId={clip.id}
              base={latest}
              recutting={p.recutting}
              error={p.recutError}
              onRecut={p.onRecut}
              sourceId={clip.source_id}
              playerVersion={shown}
              videoRef={p.videoRef}
              focusEnd={p.focusEnd}
              onFocusEndHandled={p.onFocusEndHandled}
            />
            <VersionsList
              versions={clip.versions}
              viewingId={shown?.id ?? null}
              onView={p.onViewVersion}
              onDelete={p.onDeleteVersion}
              onRetry={p.onRetryVersion}
              deletingId={p.deletingVersionId}
            />
          </section>
        )}
      </div>
    </div>
  );
}
