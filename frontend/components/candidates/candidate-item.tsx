"use client";

import { CandidateClip } from "@/components/clips/candidate-clip";
import { Badge } from "@/components/ui/badge";
import type { ClipOut } from "@/lib/api/clips";
import { ORIGIN_LABELS, type Candidate } from "@/lib/api/candidates";
import { formatTimestamp } from "@/lib/transcript";
import { cn } from "@/lib/utils";

function pct(x: number): string {
  return `${Math.round(x * 100)}%`;
}

export function rangeLabel(c: Pick<Candidate, "start_s" | "end_s">): string {
  return `${formatTimestamp(c.start_s)}–${formatTimestamp(c.end_s)}`;
}

function Breakdown({ c }: { c: Candidate }) {
  return (
    <details className="text-xs">
      <summary className="text-muted-foreground focus-visible:ring-ring w-fit cursor-pointer rounded-sm hover:underline focus-visible:ring-2 focus-visible:outline-none">
        Score breakdown
      </summary>
      <dl className="mt-1 grid grid-cols-2 gap-x-6 gap-y-0.5 sm:grid-cols-4">
        <Item label="LLM" value={pct(c.llm_score)} />
        <Item label="Loudness" value={pct(c.loudness_score)} />
        <Item label="Speech rate" value={pct(c.speech_rate_score)} />
        <Item label="Hook" value={`${c.hook_strength}/10`} />
        <Item label="Self-contained" value={`${c.self_contained}/10`} />
        <Item label="Payoff" value={`${c.payoff}/10`} />
        <Item label="Surprise" value={`${c.surprise}/10`} />
        {c.agreement_bonus > 0 && <Item label="Agreement bonus" value={`+${c.agreement_bonus}`} />}
      </dl>
    </details>
  );
}

function Item({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex gap-1">
      <dt className="text-muted-foreground">{label}:</dt>
      <dd>{value}</dd>
    </div>
  );
}

function OriginBadge({ c }: { c: Candidate }) {
  const label = ORIGIN_LABELS[c.origin] ?? c.origin;
  return (
    <Badge
      variant={c.origin === "gemma" ? "secondary" : "outline"}
      title={`${label} · model ${c.model} · prompt ${c.prompt_version}`}
    >
      {label}
    </Badge>
  );
}

interface CandidateItemProps {
  candidate: Candidate;
  playing: boolean;
  canPlay: boolean;
  onPlay: (c: Candidate) => void;
  /** The rendered clip made from this candidate, when there is one. */
  clip?: ClipOut;
  onRetryRender?: (versionId: string) => void;
  retryingRenderId?: string | null;
}

export function CandidateItem({
  candidate: c,
  playing,
  canPlay,
  onPlay,
  clip,
  onRetryRender,
  retryingRenderId = null,
}: CandidateItemProps) {
  const duration = Math.round(c.end_s - c.start_s);
  const dropped = !c.kept;
  return (
    <li
      data-testid={`candidate-${c.id}`}
      data-playing={playing ? "true" : undefined}
      className={cn(
        "space-y-2 rounded-md border p-3",
        playing && "border-primary ring-primary/40 ring-2",
        dropped && "opacity-60",
      )}
    >
      <div className="flex items-start gap-3">
        <div className="w-14 shrink-0 text-center">
          <div
            className="text-2xl leading-none font-semibold tabular-nums"
            aria-label={`Score ${Math.round(c.score)}`}
          >
            {Math.round(c.score)}
          </div>
          <div className="text-muted-foreground mt-1 text-xs">{dropped ? "dropped" : `#${c.rank}`}</div>
        </div>
        <div className="min-w-0 flex-1 space-y-1.5">
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={!canPlay}
              aria-pressed={playing}
              aria-label={`Play ${c.title} (${rangeLabel(c)})`}
              onClick={() => onPlay(c)}
              className="focus-visible:ring-ring rounded-sm text-left font-medium hover:underline focus-visible:ring-2 focus-visible:outline-none disabled:cursor-default disabled:no-underline"
            >
              {c.title}
            </button>
            <span className="text-muted-foreground font-mono text-xs tabular-nums">
              {rangeLabel(c)} · {duration}s
            </span>
            <OriginBadge c={c} />
            {c.agreement_bonus > 0 && (
              <Badge variant="success" title="Gemma and Claude picked overlapping moments">
                Agreement +{c.agreement_bonus}
              </Badge>
            )}
          </div>
          <blockquote className="text-sm italic">&ldquo;{c.hook}&rdquo;</blockquote>
          <p className="text-muted-foreground text-sm">{c.reason}</p>
          {dropped && (
            <p className="text-sm">
              <strong>Dropped:</strong> {c.dropped_reason ?? "no reason recorded"}
            </p>
          )}
          <Breakdown c={c} />
        </div>
        {clip && (
          <div className="shrink-0">
            <CandidateClip clip={clip} onRetry={(id) => onRetryRender?.(id)} retryingId={retryingRenderId} />
          </div>
        )}
      </div>
    </li>
  );
}
