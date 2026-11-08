"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { toast } from "sonner";

import { DiskUsage } from "@/components/system/disk-usage";
import { HealthStatus } from "@/components/system/health-status";
import { DiskBar, OllamaLine, QueuesTable, Warnings } from "@/components/system/status-sections";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { describeApiError } from "@/lib/api/errors";
import { enqueuePing, fetchJob } from "@/lib/api/queries";
import { fetchSystemStatus, systemKeys } from "@/lib/api/settings";

const FINISHED = new Set(["finished", "failed", "stopped", "canceled", "cancelled"]);

export function SystemPanel() {
  const health = useQuery({
    queryKey: systemKeys.status,
    queryFn: fetchSystemStatus,
    refetchInterval: 5000,
  });

  const ping = useMutation({
    mutationFn: () => enqueuePing(`ping-${Date.now()}`),
    onError: (err) => toast.error(describeApiError("Test queue", err)),
  });
  const jobId = ping.data?.job_id;

  const job = useQuery({
    queryKey: ["job", jobId],
    queryFn: () => fetchJob(jobId as string),
    enabled: !!jobId,
    refetchInterval: (q) => (q.state.data && FINISHED.has(q.state.data.status) ? false : 1000),
  });

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <h1 className="text-2xl font-semibold tracking-tight">System</h1>

      <Card>
        <CardHeader>
          <CardTitle>Health</CardTitle>
          <CardDescription>Refreshes every 5 seconds.</CardDescription>
        </CardHeader>
        <CardContent>
          {health.isPending && <p className="text-muted-foreground text-sm">Checking...</p>}
          {health.isError && (
            <p role="alert" className="text-destructive text-sm">
              {describeApiError("Health check", health.error)}
            </p>
          )}
          {health.data && (
            <div className="space-y-3">
              <HealthStatus health={health.data} />
              <OllamaLine ollama={health.data.ollama} />
            </div>
          )}
        </CardContent>
      </Card>

      {health.data && <Warnings warnings={health.data.warnings} />}

      {health.data && (
        <Card>
          <CardHeader>
            <CardTitle>Queues</CardTitle>
            <CardDescription>Jobs waiting and running, and workers listening.</CardDescription>
          </CardHeader>
          <CardContent>
            <QueuesTable queues={health.data.queues} />
          </CardContent>
        </Card>
      )}

      {health.data && (
        <Card>
          <CardHeader>
            <CardTitle>Disk</CardTitle>
            <CardDescription>Media volume.</CardDescription>
          </CardHeader>
          <CardContent>
            <DiskBar disk={health.data.disk} />
          </CardContent>
        </Card>
      )}

      <Card>
        <CardHeader>
          <CardTitle>Disk usage</CardTitle>
          <CardDescription>Space used by each video, and what a cleanup can free.</CardDescription>
        </CardHeader>
        <CardContent>
          <DiskUsage />
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Test queue</CardTitle>
          <CardDescription>
            Send a no-op job through Redis to the worker and wait for the result.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          <Button onClick={() => ping.mutate()} disabled={ping.isPending}>
            {ping.isPending ? "Enqueuing..." : "Test queue"}
          </Button>
          {jobId && (
            <div className="space-y-1 text-sm">
              <div>
                Job <code>{jobId}</code>: <strong>{job.data?.status ?? "queued"}</strong>
              </div>
              {job.data?.result && (
                <pre className="bg-muted overflow-x-auto rounded-md p-3">
                  {JSON.stringify(job.data.result, null, 2)}
                </pre>
              )}
              {job.data?.error && (
                <p role="alert" className="text-destructive">
                  Job failed: {job.data.error}. Check worker logs with `docker compose logs worker`.
                </p>
              )}
              {job.isError && (
                <p role="alert" className="text-destructive">
                  {describeApiError("Job status check", job.error)}
                </p>
              )}
              {job.data && !FINISHED.has(job.data.status) && (
                <p className="text-muted-foreground">
                  Waiting for worker. If this never finishes, run `make up` to start it.
                </p>
              )}
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
