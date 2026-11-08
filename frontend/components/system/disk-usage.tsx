"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import * as React from "react";

import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { describeApiError } from "@/lib/api/errors";
import { cleanupSource, fetchDisk, systemKeys, type SourceDisk } from "@/lib/api/settings";
import { formatBytes } from "@/lib/format";

type Outcome = { kind: "ok" | "error"; text: string };

export function DiskUsage() {
  const qc = useQueryClient();
  const disk = useQuery({ queryKey: systemKeys.disk, queryFn: fetchDisk, refetchInterval: 30000 });
  const [outcomes, setOutcomes] = React.useState<Record<string, Outcome>>({});
  const [pendingId, setPendingId] = React.useState<string | null>(null);
  const [confirm, setConfirm] = React.useState<SourceDisk | null>(null);
  const [announce, setAnnounce] = React.useState("");

  const clean = useMutation({
    mutationFn: (v: { source: SourceDisk; includeOld: boolean }) =>
      cleanupSource(v.source.source_id, v.includeOld),
    onMutate: (v) => setPendingId(v.source.source_id),
    onSuccess: (res, v) => {
      const parts = [`Freed ${formatBytes(res.freed_bytes)}`];
      if (res.removed_audio) parts.push("removed extracted audio");
      if (res.removed_versions > 0) {
        parts.push(
          `removed ${res.removed_versions} old ${res.removed_versions === 1 ? "version" : "versions"}`,
        );
      }
      const text = `${parts.join(", ")}.${res.notes.length ? ` ${res.notes.join(" ")}` : ""}`;
      setOutcomes((o) => ({ ...o, [v.source.source_id]: { kind: "ok", text } }));
      setAnnounce(`${v.source.name}: ${text}`);
      void qc.invalidateQueries({ queryKey: systemKeys.disk });
      void qc.invalidateQueries({ queryKey: systemKeys.status });
    },
    onError: (err, v) => {
      const text = `${describeApiError("Cleanup", err)} Nothing was deleted${
        (err as { status?: number }).status === 409
          ? "; wait for the running work to finish, then try again"
          : ""
      }.`;
      setOutcomes((o) => ({ ...o, [v.source.source_id]: { kind: "error", text } }));
      setAnnounce(`${v.source.name}: ${text}`);
    },
    onSettled: () => setPendingId(null),
  });

  const data = disk.data;
  return (
    <div className="space-y-3">
      {disk.isPending && <p className="text-muted-foreground text-sm">Loading disk usage...</p>}
      {disk.isError && (
        <p role="alert" className="text-destructive text-sm">
          {describeApiError("Disk usage", disk.error)}
        </p>
      )}
      {data && data.sources.length === 0 && (
        <p className="text-muted-foreground text-sm">No videos yet, so nothing to clean up.</p>
      )}
      {data && data.sources.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <caption className="sr-only">Disk usage per video</caption>
            <thead>
              <tr className="text-muted-foreground border-b text-left">
                <th scope="col" className="px-2 py-2 font-medium">
                  Video
                </th>
                <th scope="col" className="px-2 py-2 text-right font-medium">
                  Original
                </th>
                <th scope="col" className="px-2 py-2 text-right font-medium">
                  Audio
                </th>
                <th scope="col" className="px-2 py-2 text-right font-medium">
                  Renders
                </th>
                <th scope="col" className="px-2 py-2 text-right font-medium">
                  Old versions
                </th>
                <th scope="col" className="px-2 py-2 text-right font-medium">
                  Total
                </th>
                <th scope="col" className="px-2 py-2 text-right font-medium">
                  Reclaimable
                </th>
                <th scope="col" className="px-2 py-2 pl-4 font-medium">
                  Actions
                </th>
              </tr>
            </thead>
            <tbody>
              {data.sources.map((s) => {
                const busy = pendingId === s.source_id;
                const outcome = outcomes[s.source_id];
                return (
                  <tr
                    key={s.source_id}
                    className="border-b align-top last:border-0"
                    data-testid={`disk-${s.source_id}`}
                  >
                    <th
                      scope="row"
                      className="max-w-56 truncate px-2 py-2 text-left font-medium"
                      title={s.name}
                    >
                      {s.name}
                    </th>
                    <td className="px-2 py-2 text-right tabular-nums">{formatBytes(s.original_bytes)}</td>
                    <td className="px-2 py-2 text-right tabular-nums">{formatBytes(s.audio_bytes)}</td>
                    <td className="px-2 py-2 text-right tabular-nums">{formatBytes(s.renders_bytes)}</td>
                    <td className="px-2 py-2 text-right tabular-nums">{formatBytes(s.old_versions_bytes)}</td>
                    <td className="px-2 py-2 text-right tabular-nums">{formatBytes(s.total_bytes)}</td>
                    <td className="px-2 py-2 text-right tabular-nums">{formatBytes(s.reclaimable_bytes)}</td>
                    <td className="px-2 py-2 pl-4">
                      <div className="flex flex-wrap gap-2">
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={busy}
                          aria-label={`Clean up ${s.name}`}
                          onClick={() => clean.mutate({ source: s, includeOld: false })}
                        >
                          {busy ? "Cleaning..." : "Clean up"}
                        </Button>
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={busy}
                          aria-label={`Also delete old clip versions of ${s.name}`}
                          onClick={() => setConfirm(s)}
                        >
                          Also delete old clip versions
                        </Button>
                      </div>
                      {outcome && (
                        <p
                          className={`mt-1 max-w-xs text-xs ${outcome.kind === "error" ? "text-destructive" : "text-muted-foreground"}`}
                          data-testid={`outcome-${s.source_id}`}
                        >
                          {outcome.text}
                        </p>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {data && (
        <p className="text-muted-foreground text-xs">
          Clean up deletes the extracted audio (it is recreated when needed). Originals, current renders and
          the output folder are never touched. Output folder: {formatBytes(data.output_bytes)}.
        </p>
      )}
      <div role="status" aria-live="polite" className="sr-only">
        {announce}
      </div>

      <Dialog
        open={confirm !== null}
        onOpenChange={(o) => !o && setConfirm(null)}
        title="Delete old clip versions?"
        description={
          confirm
            ? `This permanently deletes the older render versions of every clip in "${confirm.name}" (about ${formatBytes(confirm.old_versions_bytes)}) and the extracted audio. It never touches the original video, the current render of each clip or your output folder. This cannot be undone.`
            : undefined
        }
      >
        <div className="flex justify-end gap-2">
          <Button type="button" variant="outline" onClick={() => setConfirm(null)}>
            Cancel
          </Button>
          <Button
            type="button"
            variant="destructive"
            onClick={() => {
              if (confirm) clean.mutate({ source: confirm, includeOld: true });
              setConfirm(null);
            }}
          >
            Delete old versions
          </Button>
        </div>
      </Dialog>
    </div>
  );
}
