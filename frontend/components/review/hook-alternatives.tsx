"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { Button } from "@/components/ui/button";
import {
  clipKeys,
  fetchHookAlternatives,
  requestHookAlternatives,
  type HookAlternatives as HookAlternativesData,
} from "@/lib/api/clips";
import { describeApiError } from "@/lib/api/errors";

export const HOOK_POLL_MS = 2000;

interface Props {
  clipId: string;
  onUse: (hook: string) => void;
  busy?: boolean;
}

/** "Regenerate 3 hook alternatives" (FR-REV-05): request, poll, pick. */
export function HookAlternatives({ clipId, onUse, busy = false }: Props) {
  const queryClient = useQueryClient();
  const query = useQuery({
    queryKey: clipKeys.hooks(clipId),
    queryFn: () => fetchHookAlternatives(clipId),
    refetchInterval: (q) => {
      const s = q.state.data?.status;
      return s === "queued" || s === "running" ? HOOK_POLL_MS : false;
    },
  });
  const request = useMutation({
    mutationFn: () => requestHookAlternatives(clipId),
    onSuccess: (data: HookAlternativesData) => queryClient.setQueryData(clipKeys.hooks(clipId), data),
  });

  const data = query.data;
  const working = data?.status === "queued" || data?.status === "running" || request.isPending;

  return (
    <section aria-label="Hook alternatives" className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <h4 className="text-sm font-medium">Hook alternatives</h4>
        <Button size="sm" variant="outline" disabled={working} onClick={() => request.mutate()}>
          {data?.status === "done" || data?.status === "failed" ? "Regenerate 3 hooks" : "Suggest 3 hooks"}
        </Button>
      </div>
      <div aria-live="polite" className="space-y-2 text-sm">
        {working && (
          <p className="text-muted-foreground" data-testid="hooks-working">
            {data?.status === "running" ? "Gemma is writing hooks..." : "Waiting for Gemma..."} The first
            request can take a few minutes while the model loads. You can keep reviewing meanwhile.
          </p>
        )}
        {request.isError && (
          <p role="alert" className="text-destructive">
            {describeApiError("Requesting hook alternatives", request.error)}
          </p>
        )}
        {query.isError && (
          <p role="alert" className="text-destructive">
            {describeApiError("Checking hook alternatives", query.error)}
          </p>
        )}
        {data?.status === "failed" && !working && (
          <p role="alert" className="text-destructive">
            Hook generation failed{data.error ? `: ${data.error}` : "."} Check that Ollama is running on this
            computer (System page), then try again.
          </p>
        )}
        {data?.status === "done" && data.hooks.length > 0 && (
          <ul className="space-y-1.5" aria-label="Suggested hooks">
            {data.hooks.map((h, i) => (
              <li key={i} className="flex items-start gap-2 rounded-md border p-2">
                <span className="min-w-0 flex-1 italic">&ldquo;{h}&rdquo;</span>
                <Button size="sm" disabled={busy} onClick={() => onUse(h)}>
                  Use this hook
                </Button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}
