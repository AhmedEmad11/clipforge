"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { campaignFileHref, campaignKeys, fetchCampaign } from "@/lib/api/campaigns";
import { clipKeys, recheckVersion, setManualChecks, type ClipVersion } from "@/lib/api/clips";
import { describeApiError } from "@/lib/api/errors";
import { manualCheckId } from "@/lib/campaigns";
import { formatDateTime } from "@/lib/format";

/** Summary state of the checks of a version, for the badge and for tests. */
export function rulesState(v: Pick<ClipVersion, "rule_results"> | null): "unchecked" | "passed" | "failed" {
  if (!v?.rule_results) return "unchecked";
  return v.rule_results.passed ? "passed" : "failed";
}

/**
 * Campaign rules, files and the checks of the viewed version (FR-CMP-09, FR-CMP-11): pass or fail
 * with the reason, manual-check ticks and a Re-check button.
 */
export function RulesPanel({
  clipId,
  campaignId,
  campaignName,
  version,
}: {
  clipId: string;
  campaignId: string;
  campaignName: string;
  version: ClipVersion | null;
}) {
  const queryClient = useQueryClient();
  const state = rulesState(version);
  const [open, setOpen] = useState(state === "failed");
  const [error, setError] = useState<string | null>(null);

  const campaign = useQuery({
    queryKey: campaignKeys.detail(campaignId),
    queryFn: () => fetchCampaign(campaignId),
    enabled: open,
    staleTime: 30_000,
  });

  const refresh = () => queryClient.invalidateQueries({ queryKey: clipKeys.detail(clipId) });
  const tick = useMutation({
    mutationFn: ({ checkId, value }: { checkId: string; value: boolean }) =>
      setManualChecks(version!.id, { [checkId]: value }),
    onSuccess: () => {
      setError(null);
      void refresh();
    },
    onError: (err) => setError(describeApiError("Saving the manual check", err)),
  });
  const recheck = useMutation({
    mutationFn: () => recheckVersion(version!.id),
    onSuccess: () => {
      setError(null);
      void refresh();
      toast.success("Checked again against the current checklist.");
    },
    onError: (err) => setError(describeApiError("Re-checking", err)),
  });

  const results = version?.rule_results?.results ?? [];
  const failedCount = results.filter((r) => !r.ok).length;
  const panelId = `rules-panel-${clipId}`;

  return (
    <section aria-label="Campaign rules" className="rounded-md border">
      <button
        type="button"
        aria-expanded={open}
        aria-controls={panelId}
        onClick={() => setOpen((o) => !o)}
        className="hover:bg-accent/50 flex w-full flex-wrap items-center gap-2 px-3 py-2 text-left text-sm"
      >
        <span aria-hidden>{open ? "▾" : "▸"}</span>
        <span className="font-medium">Campaign rules: {campaignName}</span>
        {state === "passed" && <Badge variant="success">Checks passed</Badge>}
        {state === "failed" && <Badge variant="destructive">{failedCount} failed</Badge>}
        {state === "unchecked" && <Badge variant="outline">Not checked</Badge>}
        {version?.rules_override_reason && <Badge variant="secondary">Overridden</Badge>}
      </button>
      {open && (
        <div id={panelId} className="space-y-4 border-t p-3">
          {version?.rules_override_reason && (
            <p className="rounded-md border border-amber-500/60 bg-amber-500/10 px-2 py-1 text-sm">
              <strong>Kept with override:</strong> {version.rules_override_reason}
            </p>
          )}

          {state === "unchecked" ? (
            <p className="text-muted-foreground text-sm">
              Not checked yet. The checks run when the render finishes; Keep is blocked until then unless you
              override.
            </p>
          ) : results.length === 0 ? (
            <p className="text-muted-foreground text-sm">
              This campaign has no checklist, so nothing is checked and Keep is never blocked.
            </p>
          ) : (
            <ul aria-label="Check results" className="space-y-1.5">
              {results.map((r) => {
                const checkId = manualCheckId(r.rule);
                return (
                  <li
                    key={r.rule}
                    className="flex flex-wrap items-start gap-2 text-sm"
                    data-testid={`rule-${r.rule}`}
                  >
                    {checkId ? (
                      <label className="flex items-start gap-2">
                        <input
                          type="checkbox"
                          className="mt-1"
                          checked={!!version?.manual_checks?.[checkId]}
                          disabled={tick.isPending}
                          onChange={(e) => tick.mutate({ checkId, value: e.target.checked })}
                        />
                        <span>{r.label}</span>
                      </label>
                    ) : (
                      <span>{r.label}</span>
                    )}
                    <Badge variant={r.ok ? "success" : "destructive"}>{r.ok ? "Pass" : "Fail"}</Badge>
                    {r.reason && <span className="text-muted-foreground text-xs">{r.reason}</span>}
                  </li>
                );
              })}
            </ul>
          )}

          <div className="flex flex-wrap items-center gap-3">
            <Button
              type="button"
              size="sm"
              variant="outline"
              disabled={!version || recheck.isPending || version.render_status !== "done"}
              onClick={() => recheck.mutate()}
            >
              {recheck.isPending ? "Checking..." : "Re-check"}
            </Button>
            {version?.rule_results && (
              <span className="text-muted-foreground text-xs">
                Checked {formatDateTime(version.rule_results.evaluated_at)}
              </span>
            )}
          </div>
          {error && (
            <p role="alert" className="text-destructive text-sm">
              {error}
            </p>
          )}

          {campaign.isError && (
            <p role="alert" className="text-destructive text-sm">
              {describeApiError("Loading the campaign rules", campaign.error)}
            </p>
          )}
          {campaign.data && (
            <div className="space-y-3">
              {campaign.data.rules_text ? (
                <div className="space-y-1">
                  <h4 className="text-sm font-medium">Rules</h4>
                  <pre className="bg-muted max-h-64 overflow-auto rounded-md p-2 text-xs whitespace-pre-wrap">
                    {campaign.data.rules_text}
                  </pre>
                </div>
              ) : (
                <p className="text-muted-foreground text-sm">No rules text saved for this campaign.</p>
              )}
              {campaign.data.files.length > 0 && (
                <div className="space-y-1">
                  <h4 className="text-sm font-medium">Files</h4>
                  <ul className="space-y-0.5 text-sm">
                    {campaign.data.files.map((f) => (
                      <li key={f.id}>
                        <a
                          href={campaignFileHref(f, true)}
                          target="_blank"
                          rel="noreferrer"
                          className="underline"
                        >
                          {f.filename}
                        </a>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              {campaign.data.link && (
                <p className="text-muted-foreground text-xs break-all">Link: {campaign.data.link}</p>
              )}
            </div>
          )}
          {campaign.isPending && <p className="text-muted-foreground text-sm">Loading the rules...</p>}
        </div>
      )}
    </section>
  );
}
