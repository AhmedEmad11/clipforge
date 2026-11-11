"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useRef, useState } from "react";
import { toast } from "sonner";

import { CandidatesSection } from "@/components/candidates/candidates-section";
import type { PlayRange } from "@/components/candidates/use-play-range";
import { SourceCampaignCard } from "@/components/source/source-campaign-card";
import { StageList } from "@/components/source/stage-list";
import { TranscriptPanel } from "@/components/source/transcript-viewer";
import { PERMISSION_LABELS, StatusBadge } from "@/components/videos/status-badge";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import { LanguageSelect } from "@/components/videos/language-select";
import { ApiError, describeApiError } from "@/lib/api/errors";
import {
  deleteSource,
  fetchSource,
  hasActiveStage,
  mediaUrl,
  retryStage,
  setSourceLanguage,
  sourceKeys,
  sourceName,
  type SourceDetail,
} from "@/lib/api/sources";
import { formatBytes, formatDateTime, formatDuration, formatResolution } from "@/lib/format";
import { LANGUAGE_LABELS, type SourceLanguage } from "@/lib/language";

function Meta({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div>
      <dt className="text-muted-foreground text-xs">{label}</dt>
      <dd className="text-sm">{value || "—"}</dd>
    </div>
  );
}

export function SourceView({ id }: { id: string }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [retrying, setRetrying] = useState<string | null>(null);
  const [pendingLanguage, setPendingLanguage] = useState<SourceLanguage | null>(null);
  const videoRef = useRef<HTMLVideoElement>(null);
  const [playingRange, setPlayingRange] = useState<PlayRange | null>(null);

  const query = useQuery({
    queryKey: sourceKeys.detail(id),
    queryFn: () => fetchSource(id),
    refetchInterval: (q) => {
      if (q.state.error) return false;
      const d = q.state.data;
      return d && hasActiveStage(d.stages) ? 1500 : false;
    },
  });

  const retry = useMutation({
    mutationFn: (stage: string) => {
      setRetrying(stage);
      return retryStage(id, stage);
    },
    onSuccess: (data) => {
      queryClient.setQueryData(sourceKeys.detail(id), data);
      queryClient.invalidateQueries({ queryKey: sourceKeys.list() });
      toast.success("Stage queued for retry.");
    },
    onError: (err) => toast.error(describeApiError("Retry", err)),
    onSettled: () => setRetrying(null),
  });

  const changeLanguage = useMutation({
    mutationFn: (language: SourceLanguage) => setSourceLanguage(id, language),
    onSuccess: (data) => {
      queryClient.setQueryData(sourceKeys.detail(id), data);
      queryClient.invalidateQueries({ queryKey: sourceKeys.list() });
      const retranscribing = data.stages.some((st) => st.stage === "transcribe");
      toast.success(
        retranscribing
          ? `Language set to ${LANGUAGE_LABELS[data.language]}. Re-transcribing.`
          : `Language set to ${LANGUAGE_LABELS[data.language]}.`,
      );
    },
    onError: (err) => toast.error(describeApiError("Changing the language", err)),
    onSettled: () => setPendingLanguage(null),
  });

  const remove = useMutation({
    mutationFn: () => deleteSource(id),
    onSuccess: () => {
      const name = query.data ? sourceName(query.data) : "Video";
      queryClient.removeQueries({ queryKey: sourceKeys.detail(id) });
      queryClient.invalidateQueries({ queryKey: sourceKeys.list() });
      setConfirmDelete(false);
      toast.success(`Deleted ${name} and all its files.`);
      router.push("/videos");
    },
    onError: (err) => toast.error(describeApiError("Delete", err)),
  });

  if (query.isPending) return <p className="text-muted-foreground text-sm">Loading...</p>;

  if (query.isError) {
    const notFound = query.error instanceof ApiError && query.error.status === 404;
    return (
      <div className="mx-auto max-w-2xl space-y-4">
        <h1 className="text-2xl font-semibold tracking-tight">{notFound ? "Video not found" : "Video"}</h1>
        <p role="alert" className={notFound ? "text-sm" : "text-destructive text-sm"}>
          {notFound
            ? "This video does not exist. It may have been deleted."
            : describeApiError("Loading the video", query.error)}
        </p>
        <Button variant="outline" onClick={() => router.push("/videos")}>
          Back to videos
        </Button>
      </div>
    );
  }

  const s: SourceDetail = query.data;
  const name = sourceName(s);
  const transcribeRun = s.stages.find((st) => st.stage === "transcribe");
  const hasTranscript = transcribeRun?.status === "done";
  const stageRunning = s.stages.some((st) => st.status === "running");
  const onLanguageChange = (next: SourceLanguage) => {
    if (next === s.language) return;
    // A transcript exists or has been attempted: changing the language re-runs Transcribe.
    if (transcribeRun && (hasTranscript || transcribeRun.status === "failed")) setPendingLanguage(next);
    else changeLanguage.mutate(next);
  };
  const hasVideo = !!s.file_path && s.status !== "uploading" && s.status !== "downloading";

  return (
    <div className={hasVideo ? "mx-auto max-w-6xl space-y-6" : "mx-auto max-w-3xl space-y-6"}>
      <div className="space-y-2">
        <Link href="/videos" className="text-muted-foreground text-sm hover:underline">
          ← Videos
        </Link>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0 space-y-2">
            <h1 className="text-2xl font-semibold tracking-tight break-words">{name}</h1>
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <StatusBadge status={s.status} />
              {s.campaign_id && s.campaign_name && (
                <Link href={`/campaigns/${s.campaign_id}`} className="hover:underline">
                  <Badge variant="outline">Campaign: {s.campaign_name}</Badge>
                </Link>
              )}
              <span className="text-muted-foreground">
                {s.origin === "upload" ? "Uploaded file" : s.origin === "inbox" ? "Inbox" : "From URL"}
              </span>
            </div>
          </div>
          <Button variant="destructive" onClick={() => setConfirmDelete(true)}>
            Delete
          </Button>
        </div>
        {s.origin === "url" && s.url && (
          <p className="text-muted-foreground text-sm break-all">Source URL: {s.url}</p>
        )}
        <p className="text-sm">
          <strong>{PERMISSION_LABELS[s.permission_type]}:</strong> {s.permission_note}
        </p>
        <div className="max-w-xs">
          <LanguageSelect
            idPrefix="source-language"
            value={s.language}
            disabled={changeLanguage.isPending || stageRunning}
            onChange={onLanguageChange}
          />
          {stageRunning && (
            <p className="text-muted-foreground mt-1 text-xs">
              The language can be changed again when the running stage finishes.
            </p>
          )}
        </div>
        {s.error && s.stages.every((st) => st.status !== "failed") && (
          <p role="alert" className="text-destructive text-sm">
            {s.error}
          </p>
        )}
      </div>

      {hasVideo && (
        <div className="grid gap-6 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
          <div className="lg:sticky lg:top-4 lg:self-start">
            <video
              ref={videoRef}
              src={mediaUrl(s.id)}
              controls
              preload="metadata"
              aria-label="Video player"
              className="aspect-video w-full rounded-md bg-black"
            />
          </div>
          <TranscriptPanel
            sourceId={s.id}
            stage={s.stages.find((st) => st.stage === "transcribe")}
            videoRef={videoRef}
            highlight={playingRange}
          />
        </div>
      )}

      <SourceCampaignCard
        key={`${s.campaign_id}|${s.watermark_mode}|${JSON.stringify(s.custom_watermark)}`}
        source={s}
      />

      <CandidatesSection
        sourceId={s.id}
        stages={s.stages}
        videoRef={videoRef}
        hasVideo={hasVideo}
        onPlayingChange={setPlayingRange}
      />

      <Card>
        <CardHeader>
          <CardTitle>Details</CardTitle>
        </CardHeader>
        <CardContent>
          <dl className="grid grid-cols-2 gap-4 sm:grid-cols-3">
            <Meta label="Duration" value={formatDuration(s.duration_s)} />
            <Meta label="Resolution" value={formatResolution(s.width, s.height)} />
            <Meta label="Frame rate" value={s.fps ? `${Number(s.fps.toFixed(2))} fps` : null} />
            <Meta label="Video codec" value={s.video_codec} />
            <Meta label="Audio codec" value={s.audio_codec} />
            <Meta label="File size" value={formatBytes(s.size_bytes)} />
            <Meta label="Disk usage" value={formatBytes(s.disk_usage_bytes)} />
            <Meta label="Added" value={formatDateTime(s.created_at)} />
          </dl>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Pipeline</CardTitle>
          <CardDescription>
            {hasActiveStage(s.stages)
              ? "Refreshing automatically."
              : "Retry a stage if it failed or looks stuck."}
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          {s.status === "uploading" && s.stages.length === 0 && (
            <p className="text-muted-foreground text-sm">
              The upload has not finished. If you closed the browser during the upload, delete this video and
              add it again.
            </p>
          )}
          <StageList stages={s.stages} onRetry={(stage) => retry.mutate(stage)} retrying={retrying} />
        </CardContent>
      </Card>

      <Dialog
        open={pendingLanguage !== null}
        onOpenChange={(open) => {
          if (!open && !changeLanguage.isPending) setPendingLanguage(null);
        }}
        dismissible={!changeLanguage.isPending}
        title={pendingLanguage ? `Re-transcribe in ${LANGUAGE_LABELS[pendingLanguage]}?` : "Re-transcribe?"}
        description="The current transcript will be replaced."
      >
        <div className="flex justify-end gap-2">
          <Button
            variant="outline"
            onClick={() => setPendingLanguage(null)}
            disabled={changeLanguage.isPending}
          >
            Cancel
          </Button>
          <Button
            onClick={() => pendingLanguage && changeLanguage.mutate(pendingLanguage)}
            disabled={changeLanguage.isPending}
          >
            {changeLanguage.isPending ? "Starting..." : "Re-transcribe"}
          </Button>
        </div>
      </Dialog>

      <Dialog
        open={confirmDelete}
        onOpenChange={setConfirmDelete}
        dismissible={!remove.isPending}
        title="Delete this video?"
        description={`"${name}" and all of its files (original, derived media, clips) will be permanently removed. This cannot be undone.`}
      >
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={() => setConfirmDelete(false)} disabled={remove.isPending}>
            Cancel
          </Button>
          <Button variant="destructive" onClick={() => remove.mutate()} disabled={remove.isPending}>
            {remove.isPending ? "Deleting..." : "Delete video and files"}
          </Button>
        </div>
      </Dialog>
    </div>
  );
}
