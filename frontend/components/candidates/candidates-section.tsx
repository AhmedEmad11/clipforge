"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";

import { AskClaudePanel } from "@/components/candidates/ask-claude-panel";
import { CandidateItem } from "@/components/candidates/candidate-item";
import { usePlayRange, type PlayRange } from "@/components/candidates/use-play-range";
import { CandidateClip } from "@/components/clips/candidate-clip";
import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import { candidateKeys, fetchCandidates, splitCandidates, type Candidate } from "@/lib/api/candidates";
import { clipKeys, fetchSourceClips, isRenderActive, retryVersion, type ClipOut } from "@/lib/api/clips";
import { describeApiError } from "@/lib/api/errors";
import type { StageRun } from "@/lib/api/sources";
import { formatPercent } from "@/lib/format";

interface CandidatesSectionProps {
  sourceId: string;
  stages: StageRun[];
  videoRef: React.RefObject<HTMLVideoElement | null>;
  hasVideo: boolean;
  /** Called with the playing range (or null) so the transcript can highlight it. */
  onPlayingChange?: (range: PlayRange | null) => void;
}

export function CandidatesSection({
  sourceId,
  stages,
  videoRef,
  hasVideo,
  onPlayingChange,
}: CandidatesSectionProps) {
  const [showDropped, setShowDropped] = useState(false);
  const detect = stages.find((s) => s.stage === "detect_highlights");
  const transcribe = stages.find((s) => s.stage === "transcribe");
  const detectDone = detect?.status === "done";
  const detectFailed = detect?.status === "failed";
  const hasTranscript = transcribe?.status === "done";
  const { playing, play } = usePlayRange(videoRef, hasVideo);

  useEffect(() => {
    onPlayingChange?.(playing);
  }, [playing, onPlayingChange]);

  const query = useQuery({
    queryKey: candidateKeys.list(sourceId, detect?.finished_at ?? null),
    queryFn: () => fetchCandidates(sourceId),
    // Candidates appear while detection runs only after it finishes; keep checking until then.
    refetchInterval: (q) => (q.state.error || detectDone || detectFailed ? false : 3000),
  });

  const queryClient = useQueryClient();
  const clipsQuery = useQuery({
    queryKey: clipKeys.bySource(sourceId),
    queryFn: () => fetchSourceClips(sourceId),
    // Renders run in the background: poll while any clip is still being made.
    refetchInterval: (q) => (q.state.data?.some((c) => isRenderActive(c.current_version)) ? 2500 : false),
  });
  const clipByCandidate = useMemo(() => {
    const m = new Map<string, ClipOut>();
    for (const c of clipsQuery.data ?? []) if (c.candidate_id) m.set(c.candidate_id, c);
    return m;
  }, [clipsQuery.data]);
  const manualClips = useMemo(
    () => (clipsQuery.data ?? []).filter((c) => !c.candidate_id),
    [clipsQuery.data],
  );
  const [retryingRender, setRetryingRender] = useState<string | null>(null);
  const retryRender = useMutation({
    mutationFn: (versionId: string) => {
      setRetryingRender(versionId);
      return retryVersion(versionId);
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: clipKeys.bySource(sourceId) });
      toast.success("Render queued again.");
    },
    onError: (err) => toast.error(describeApiError("Retrying the render", err)),
    onSettled: () => setRetryingRender(null),
  });

  const { kept, dropped } = useMemo(() => splitCandidates(query.data ?? []), [query.data]);

  const onPlay = (c: Candidate) => play({ id: c.id, start: c.start_s, end: c.end_s });

  let body: React.ReactNode;
  if (query.isError) {
    body = (
      <div className="space-y-2">
        <p role="alert" className="text-destructive text-sm">
          {describeApiError("Loading candidates", query.error)}
        </p>
        <Button size="sm" variant="outline" onClick={() => query.refetch()}>
          Try again
        </Button>
      </div>
    );
  } else if (query.isPending) {
    body = <p className="text-muted-foreground text-sm">Loading candidates...</p>;
  } else if (kept.length === 0 && !(showDropped && dropped.length > 0)) {
    if (detectFailed) {
      body = (
        <p role="alert" className="text-destructive text-sm">
          The Detect highlights stage failed{detect?.error ? `: ${detect.error}` : "."} See the Pipeline
          section below and use Retry stage on Detect highlights.
        </p>
      );
    } else if (!detectDone) {
      const running = detect?.status === "running";
      body = (
        <div className="space-y-2">
          <p className="text-muted-foreground text-sm">
            {!hasTranscript
              ? "Candidates will appear after the Transcribe and Detect highlights stages finish."
              : "Candidates will appear after the Detect highlights stage finishes."}
          </p>
          {running && detect?.progress != null && (
            <div className="flex items-center gap-2">
              <Progress value={detect.progress * 100} label="Detect highlights progress" />
              <span className="text-muted-foreground w-10 text-right text-xs">
                {formatPercent(detect.progress)}
              </span>
            </div>
          )}
        </div>
      );
    } else {
      body = (
        <p className="text-muted-foreground text-sm">
          No candidates were found for this video. Try Ask Claude below, or retry Detect highlights from the
          Pipeline section.
        </p>
      );
    }
  } else {
    const shown = showDropped ? [...kept, ...dropped] : kept;
    body = (
      <ol className="space-y-2" aria-label="Candidates">
        {shown.map((c) => (
          <CandidateItem
            key={c.id}
            candidate={c}
            playing={playing?.id === c.id}
            canPlay={hasVideo}
            onPlay={onPlay}
            clip={clipByCandidate.get(c.id)}
            onRetryRender={(id) => retryRender.mutate(id)}
            retryingRenderId={retryingRender}
          />
        ))}
      </ol>
    );
  }

  return (
    <section aria-label="Candidates section" className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-lg font-semibold">Candidates</h2>
        {dropped.length > 0 && (
          <label className="flex items-center gap-1.5 text-xs">
            <input type="checkbox" checked={showDropped} onChange={(e) => setShowDropped(e.target.checked)} />
            Show dropped ({dropped.length})
          </label>
        )}
      </div>
      {detectFailed && kept.length > 0 && (
        <p role="alert" className="text-destructive text-sm">
          The Detect highlights stage failed{detect?.error ? `: ${detect.error}` : "."} Candidates below are
          from an earlier run. Use Retry stage in the Pipeline section.
        </p>
      )}
      {body}
      {manualClips.length > 0 && (
        <div className="space-y-2">
          <h3 className="font-medium">Manual clips</h3>
          <ul className="flex flex-wrap gap-4" aria-label="Manual clips">
            {manualClips.map((c) => (
              <li key={c.id} className="space-y-1">
                <p className="max-w-32 truncate text-sm font-medium">{c.title ?? "Untitled clip"}</p>
                <CandidateClip
                  clip={c}
                  onRetry={(id) => retryRender.mutate(id)}
                  retryingId={retryingRender}
                />
              </li>
            ))}
          </ul>
        </div>
      )}
      <AskClaudePanel sourceId={sourceId} hasTranscript={hasTranscript} />
    </section>
  );
}
