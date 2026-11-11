"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";

import { InboxCard } from "@/components/videos/inbox-card";
import { AddVideoDialog } from "@/components/videos/add-video-dialog";
import { StatusBadge, stageLabel } from "@/components/videos/status-badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import { describeApiError } from "@/lib/api/errors";
import { fetchSources, isSourceActive, sourceKeys, sourceName, type SourceSummary } from "@/lib/api/sources";
import { formatBytes, formatDateTime, formatDuration, formatPercent, formatResolution } from "@/lib/format";

const ORIGIN_LABELS: Record<string, string> = { upload: "Upload", url: "URL", inbox: "Inbox" };

export function originLabel(origin: string): string {
  return ORIGIN_LABELS[origin] ?? origin;
}

export function StageCell({ source }: { source: SourceSummary }) {
  if (!source.current_stage) return <span className="text-muted-foreground">—</span>;
  const progress = source.current_stage_progress;
  return (
    <div className="space-y-1">
      <div className="flex items-center gap-2">
        <span>{stageLabel(source.current_stage)}</span>
        {source.current_stage_status && <StatusBadge kind="stage" status={source.current_stage_status} />}
      </div>
      {source.current_stage_status === "running" && progress != null && (
        <div className="flex items-center gap-2">
          <Progress
            value={progress * 100}
            label={`${stageLabel(source.current_stage)} progress`}
            className="w-24"
          />
          <span className="text-muted-foreground text-xs">{formatPercent(progress)}</span>
        </div>
      )}
    </div>
  );
}

export function VideoTable({ items }: { items: SourceSummary[] }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <caption className="sr-only">Videos</caption>
        <thead className="text-muted-foreground border-b text-xs">
          <tr>
            {["Name", "Origin", "Status", "Stage", "Duration", "Resolution", "Size", "Added"].map((h) => (
              <th key={h} scope="col" className="px-2 py-2 font-medium">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {items.map((s) => (
            <tr key={s.id} className="hover:bg-accent/50 border-b last:border-0">
              <td className="max-w-64 px-2 py-2">
                <Link
                  href={`/videos/${s.id}`}
                  className="block truncate font-medium hover:underline"
                  title={sourceName(s)}
                >
                  {sourceName(s)}
                </Link>
                {s.campaign_name && (
                  <span className="text-muted-foreground block truncate text-xs">
                    Campaign: {s.campaign_name}
                  </span>
                )}
              </td>
              <td className="px-2 py-2">{originLabel(s.origin)}</td>
              <td className="px-2 py-2">
                <StatusBadge status={s.status} />
              </td>
              <td className="px-2 py-2">
                <StageCell source={s} />
              </td>
              <td className="px-2 py-2 whitespace-nowrap">{formatDuration(s.duration_s)}</td>
              <td className="px-2 py-2 whitespace-nowrap">{formatResolution(s.width, s.height)}</td>
              <td className="px-2 py-2 whitespace-nowrap" title="Size on disk (all files)">
                {formatBytes(s.disk_usage_bytes || s.size_bytes)}
              </td>
              <td className="px-2 py-2 whitespace-nowrap">{formatDateTime(s.created_at)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function VideoList() {
  const [adding, setAdding] = useState(false);
  const sources = useQuery({
    queryKey: sourceKeys.list(),
    queryFn: fetchSources,
    refetchInterval: (q) => (q.state.data?.some(isSourceActive) ? 2000 : false),
  });

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-semibold tracking-tight">Videos</h1>
        <Button onClick={() => setAdding(true)}>Add video</Button>
      </div>

      <InboxCard />

      <Card>
        <CardHeader>
          <CardTitle>Sources</CardTitle>
          <CardDescription>
            Uploaded and downloaded videos. Progress refreshes while work is running.
          </CardDescription>
        </CardHeader>
        <CardContent>
          {sources.isPending && <p className="text-muted-foreground text-sm">Loading...</p>}
          {sources.isError && (
            <p role="alert" className="text-destructive text-sm">
              {describeApiError("Loading videos", sources.error)}
            </p>
          )}
          {sources.data && sources.data.length === 0 && (
            <div className="flex flex-col items-center gap-3 py-10 text-center">
              <p className="font-medium">No videos yet</p>
              <p className="text-muted-foreground text-sm">Upload a file or paste a link to get started.</p>
              <Button onClick={() => setAdding(true)}>Add video</Button>
            </div>
          )}
          {sources.data && sources.data.length > 0 && <VideoTable items={sources.data} />}
        </CardContent>
      </Card>

      <AddVideoDialog open={adding} onOpenChange={setAdding} />
    </div>
  );
}
