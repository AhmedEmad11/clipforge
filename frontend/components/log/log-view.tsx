"use client";

import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";

import { LogClipRow } from "@/components/log/log-clip-row";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Select } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  CLIP_STATUSES,
  clipKeys,
  fetchLog,
  STATUS_LABELS,
  zipUrl,
  type ClipStatus,
  type LogSource,
} from "@/lib/api/clips";
import { campaignKeys, fetchCampaigns } from "@/lib/api/campaigns";
import { describeApiError } from "@/lib/api/errors";
import { fetchSources, sourceKeys, sourceName } from "@/lib/api/sources";
import { formatDateTime } from "@/lib/format";
import { cn } from "@/lib/utils";

function Counts({ counts }: { counts: LogSource["status_counts"] }) {
  return (
    <ul className="flex flex-wrap gap-x-3 text-sm" aria-label="Clips by status">
      {CLIP_STATUSES.map((s) => (
        <li key={s} className={counts[s] ? "" : "text-muted-foreground"}>
          {STATUS_LABELS[s]}: <strong>{counts[s] ?? 0}</strong>
        </li>
      ))}
    </ul>
  );
}

function SourceCard({ source }: { source: LogSource }) {
  const keptCount = source.status_counts["kept"] ?? 0;
  return (
    <Card data-testid={`log-source-${source.id}`}>
      <CardHeader className="space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <CardTitle className="min-w-0 break-words">
            <Link href={`/videos/${source.id}`} className="hover:underline">
              {source.name}
            </Link>
          </CardTitle>
          <div className="flex gap-2">
            <Link
              href={`/review?source=${source.id}`}
              className={cn(buttonVariants({ variant: "outline", size: "sm" }))}
            >
              Review
            </Link>
            {keptCount > 0 && (
              <a
                href={zipUrl({ sourceId: source.id, status: "kept" })}
                download
                className={cn(buttonVariants({ variant: "outline", size: "sm" }))}
              >
                Download kept as ZIP
              </a>
            )}
          </div>
        </div>
        <p className="text-muted-foreground flex flex-wrap items-center gap-2 text-xs">
          <span>Added {formatDateTime(source.created_at)}</span>
          {source.campaign_id && source.campaign_name && (
            <Link href={`/campaigns/${source.campaign_id}`} className="hover:underline">
              <Badge variant="outline">Campaign: {source.campaign_name}</Badge>
            </Link>
          )}
        </p>
        <Counts counts={source.status_counts} />
      </CardHeader>
      <CardContent>
        {source.clips.length === 0 ? (
          <p className="text-muted-foreground text-sm">No clips for this video yet.</p>
        ) : (
          <ul className="space-y-3" aria-label={`Clips of ${source.name}`}>
            {source.clips.map((c) => (
              <LogClipRow key={c.id} clip={c} />
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}

export function LogView() {
  const [sourceId, setSourceId] = useState<string | null>(null);
  const [status, setStatus] = useState<ClipStatus | null>(null);
  const [campaignId, setCampaignId] = useState<string | null>(null);
  const campaigns = useQuery({
    queryKey: campaignKeys.list(null),
    queryFn: () => fetchCampaigns(null),
    staleTime: 30_000,
  });
  const sources = useQuery({ queryKey: sourceKeys.list(), queryFn: fetchSources, staleTime: 30_000 });
  const log = useInfiniteQuery({
    queryKey: clipKeys.log(sourceId, status, campaignId),
    queryFn: ({ pageParam }) => fetchLog(sourceId, status, pageParam, 20, campaignId),
    initialPageParam: 0,
    getNextPageParam: (last, all) => {
      const loaded = all.reduce((n, p) => n + p.items.length, 0);
      return loaded < last.total ? loaded : undefined;
    },
  });
  const items = log.data?.pages.flatMap((p) => p.items) ?? [];
  const filtered = sourceId !== null || status !== null || campaignId !== null;

  let body: React.ReactNode;
  if (log.isError) {
    body = (
      <div className="space-y-2">
        <p role="alert" className="text-destructive text-sm">
          {describeApiError("Loading the Log", log.error)}
        </p>
        <Button variant="outline" onClick={() => log.refetch()}>
          Try again
        </Button>
      </div>
    );
  } else if (log.isPending) {
    body = (
      <div className="space-y-3" aria-label="Loading the Log">
        {[0, 1].map((i) => (
          <div key={i} aria-hidden className="bg-muted h-40 animate-pulse rounded-md" />
        ))}
      </div>
    );
  } else if (items.length === 0) {
    body = (
      <div className="space-y-2 rounded-md border border-dashed p-8 text-center">
        <p className="font-medium">{filtered ? "Nothing matches these filters." : "The Log is empty."}</p>
        <p className="text-muted-foreground text-sm">
          {filtered
            ? "Clear the filters to see every video."
            : "Add a video on the Videos page. Its clips appear here once they are made."}
        </p>
        {!filtered && (
          <Link href="/videos" className={cn(buttonVariants({ variant: "outline" }))}>
            Go to Videos
          </Link>
        )}
      </div>
    );
  } else {
    body = (
      <div className="space-y-4">
        {items.map((s) => (
          <SourceCard key={s.id} source={s} />
        ))}
        {log.hasNextPage && (
          <Button
            variant="outline"
            disabled={log.isFetchingNextPage}
            onClick={() => void log.fetchNextPage()}
          >
            {log.isFetchingNextPage ? "Loading..." : "Load more videos"}
          </Button>
        )}
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-4xl space-y-4">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Log</h1>
        <p className="text-muted-foreground text-sm">
          Every video, its clips and where you posted them. Links are entered by hand and never opened by
          ClipForge.
        </p>
      </div>
      <div className="flex flex-wrap items-end gap-3" role="search" aria-label="Log filters">
        <div className="space-y-1">
          <Label htmlFor="log-source">Video</Label>
          <Select
            id="log-source"
            value={sourceId ?? ""}
            onChange={(e) => setSourceId(e.target.value || null)}
            className="w-64"
          >
            <option value="">All videos</option>
            {(sources.data ?? []).map((s) => (
              <option key={s.id} value={s.id}>
                {sourceName(s)}
              </option>
            ))}
          </Select>
        </div>
        <div className="space-y-1">
          <Label htmlFor="log-campaign">Campaign</Label>
          <Select
            id="log-campaign"
            value={campaignId ?? ""}
            onChange={(e) => setCampaignId(e.target.value || null)}
            className="w-52"
          >
            <option value="">All campaigns</option>
            {(campaigns.data ?? []).map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </Select>
        </div>
        <div className="space-y-1">
          <Label htmlFor="log-status">Status</Label>
          <Select
            id="log-status"
            value={status ?? ""}
            onChange={(e) => setStatus((e.target.value || null) as ClipStatus | null)}
            className="w-40"
          >
            <option value="">All statuses</option>
            {CLIP_STATUSES.map((s) => (
              <option key={s} value={s}>
                {STATUS_LABELS[s]}
              </option>
            ))}
          </Select>
        </div>
      </div>
      {body}
    </div>
  );
}
