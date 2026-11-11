"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";

import { ClipStatusBadge } from "@/components/clips/clip-status-badge";
import { NotesField } from "@/components/clips/notes-field";
import { RulesBadge } from "@/components/log/rules-badge";
import { PostLinks, type PostLinkValues } from "@/components/log/post-links";
import { Badge } from "@/components/ui/badge";
import { Select } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  addPostLink,
  CLIP_STATUSES,
  clipTitle,
  deletePostLink,
  KeepBlockedError,
  mediaHref,
  patchClip,
  STATUS_LABELS,
  updatePostLink,
  type ClipStatus,
  type LogClip,
} from "@/lib/api/clips";
import { describeApiError } from "@/lib/api/errors";
import { formatDuration } from "@/lib/format";

export function LogClipRow({ clip }: { clip: LogClip }) {
  const queryClient = useQueryClient();
  const [linkError, setLinkError] = useState<string | null>(null);
  const [statusError, setStatusError] = useState<string | null>(null);
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["log"] });
  const refreshAll = () => {
    refresh();
    queryClient.invalidateQueries({ queryKey: ["clips"] });
  };

  const setStatus = useMutation({
    mutationFn: (status: ClipStatus) => patchClip(clip.id, { status }),
    onSuccess: () => {
      setStatusError(null);
      refreshAll();
    },
    onError: (err) =>
      setStatusError(
        err instanceof KeepBlockedError
          ? `Keep is blocked by the campaign rules: ${err.failedRules.map((r) => `${r.label} (${r.reason})`).join("; ")} Open the clip in Review to tick the checks or keep it with a reason.`
          : describeApiError("Changing the status", err),
      ),
  });

  const add = useMutation({
    mutationFn: (v: PostLinkValues) =>
      addPostLink(clip.id, { platform: v.platform, url: v.url, posted_at: v.posted_at || null }),
    onSuccess: (data) => {
      setLinkError(null);
      refreshAll();
      toast.success(
        data.clip_status === "posted" ? "Link added. The clip is now marked as posted." : "Link added.",
      );
    },
    onError: (err) => setLinkError(describeApiError("Adding the link", err)),
  });
  const edit = useMutation({
    mutationFn: ({ id, v }: { id: string; v: PostLinkValues }) =>
      updatePostLink(id, { platform: v.platform, url: v.url, posted_at: v.posted_at || null }),
    onSuccess: () => {
      setLinkError(null);
      refresh();
    },
    onError: (err) => setLinkError(describeApiError("Saving the link", err)),
  });
  const remove = useMutation({
    mutationFn: (id: string) => deletePostLink(id),
    onSuccess: () => {
      setLinkError(null);
      refreshAll();
      toast.success("Link deleted. The clip status was not changed.");
    },
    onError: (err) => setLinkError(describeApiError("Deleting the link", err)),
  });

  const title = clipTitle(clip);
  const thumb = mediaHref(clip.thumbnail_url);

  return (
    <li data-testid={`log-clip-${clip.id}`} className="space-y-3 rounded-md border p-3">
      <div className="flex flex-wrap items-start gap-3">
        {thumb ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={thumb}
            alt=""
            loading="lazy"
            className="bg-muted h-24 w-14 shrink-0 rounded object-cover"
          />
        ) : (
          <div className="bg-muted h-24 w-14 shrink-0 rounded" aria-hidden />
        )}
        <div className="min-w-0 flex-1 space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-medium">{title}</span>
            <ClipStatusBadge status={clip.status} />
            {clip.origin === "manual" && <Badge variant="outline">Manual</Badge>}
            <RulesBadge rulesPassed={clip.rules_passed} overrideReason={clip.rules_override_reason} />
            {clip.output_state === "copied" && <Badge variant="success">In output folder</Badge>}
            {clip.output_state === "pending" && <Badge variant="outline">Output copy pending</Badge>}
          </div>
          <p className="text-muted-foreground text-xs">
            {clip.score != null && <>score {Math.round(clip.score)} · </>}
            {clip.duration_s != null && <>{formatDuration(clip.duration_s)} · </>}
            {clip.render_status && clip.render_status !== "done" && <>render {clip.render_status}</>}
          </p>
          {clip.rules_override_reason && (
            <p className="text-sm">
              <strong>Override reason:</strong> {clip.rules_override_reason}
            </p>
          )}
          {clip.status === "rejected" && clip.reject_reason && (
            <p className="text-sm">
              <strong>Rejected:</strong> {clip.reject_reason}
            </p>
          )}
          <div className="flex items-center gap-2">
            <Label htmlFor={`status-${clip.id}`} className="text-xs">
              Status
            </Label>
            <Select
              id={`status-${clip.id}`}
              className="h-8 w-36"
              value={clip.status}
              disabled={setStatus.isPending}
              onChange={(e) => setStatus.mutate(e.target.value as ClipStatus)}
            >
              {CLIP_STATUSES.map((s) => (
                <option key={s} value={s}>
                  {STATUS_LABELS[s]}
                </option>
              ))}
            </Select>
          </div>
          {statusError && (
            <p role="alert" className="text-destructive text-sm">
              {statusError}
            </p>
          )}
        </div>
      </div>
      <NotesField clipId={clip.id} initial={clip.notes} rows={2} />
      <PostLinks
        clipId={clip.id}
        links={clip.post_links}
        pending={add.isPending || edit.isPending}
        error={linkError}
        onAdd={(v) => add.mutateAsync(v)}
        onEdit={(id, v) => edit.mutateAsync({ id, v })}
        onDelete={(id) => remove.mutate(id)}
      />
    </li>
  );
}
