"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { buttonVariants } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { claudeBundleUrl, ImportError, importCandidates } from "@/lib/api/candidates";
import { cn } from "@/lib/utils";

interface Result {
  kind: "success" | "error";
  message: string;
  errors: string[];
}

export function AskClaudePanel({ sourceId, hasTranscript }: { sourceId: string; hasTranscript: boolean }) {
  const queryClient = useQueryClient();
  const [result, setResult] = useState<Result | null>(null);

  const mutation = useMutation({
    mutationFn: async (file: File) => importCandidates(sourceId, await file.text()),
    onSuccess: (data) => {
      const n = data.filter((c) => c.origin === "claude_import" && c.kept).length;
      setResult({
        kind: "success",
        message: `Imported ${n} candidate${n === 1 ? "" : "s"}; list updated.`,
        errors: [],
      });
      queryClient.invalidateQueries({ queryKey: ["sources", "candidates", sourceId] });
    },
    onError: (err) => {
      if (err instanceof ImportError && err.status === 409) {
        setResult({
          kind: "error",
          message:
            "The transcript is not ready yet. Wait for the Transcribe stage to finish, then import again.",
          errors: [],
        });
      } else if (err instanceof ImportError && err.status === 422) {
        setResult({
          kind: "error",
          message: `${err.message} Fix the file or ask Claude to answer again, then re-import. Nothing was changed.`,
          errors: err.errors,
        });
      } else {
        const detail = err instanceof Error ? err.message : "";
        setResult({
          kind: "error",
          message: detail
            ? `Import failed: ${detail}`
            : "Import failed: API unreachable. Run `make up` and check that the api container is running.",
          errors: [],
        });
      }
    },
  });

  return (
    <section aria-label="Ask Claude" className="space-y-3 rounded-md border p-3">
      <h3 className="font-medium">Ask Claude for a second opinion</h3>
      <ol className="text-muted-foreground list-decimal space-y-1 pl-5 text-sm">
        <li>Download the prompt file below.</li>
        <li>Open it in Claude (your own subscription) and ask for the JSON answer.</li>
        <li>Save Claude&apos;s reply as a .json file and import it here.</li>
      </ol>
      <div className="flex flex-wrap items-end gap-4">
        {hasTranscript ? (
          <a href={claudeBundleUrl(sourceId)} download className={cn(buttonVariants({ variant: "outline" }))}>
            Download prompt for Claude
          </a>
        ) : (
          <span className="text-muted-foreground text-sm">
            The prompt is available after the Transcribe stage finishes.
          </span>
        )}
        <div className="space-y-1">
          <Label htmlFor={`claude-import-${sourceId}`}>Import Claude&apos;s answer</Label>
          <input
            id={`claude-import-${sourceId}`}
            type="file"
            accept=".json,.md,.txt,application/json,text/markdown,text/plain"
            disabled={mutation.isPending || !hasTranscript}
            className="focus-visible:ring-ring block text-sm file:mr-3 file:rounded-md file:border file:px-3 file:py-1.5 file:text-sm focus-visible:ring-2 focus-visible:outline-none"
            onChange={(e) => {
              const file = e.target.files?.[0];
              e.target.value = "";
              if (!file) return;
              setResult(null);
              mutation.mutate(file);
            }}
          />
        </div>
      </div>
      <p className="text-muted-foreground text-xs">
        Importing again replaces the previous Claude import. Gemma&apos;s candidates are not affected.
      </p>
      <div aria-live="polite" role="status" data-testid="import-result">
        {mutation.isPending && <p className="text-sm">Importing...</p>}
        {result?.kind === "success" && (
          <p className="text-sm text-emerald-700 dark:text-emerald-400">{result.message}</p>
        )}
        {result?.kind === "error" && (
          <div className="text-destructive space-y-1 text-sm">
            <p>{result.message}</p>
            {result.errors.length > 0 && (
              <ul className="list-disc pl-5">
                {result.errors.map((e, i) => (
                  <li key={i}>{e}</li>
                ))}
              </ul>
            )}
          </div>
        )}
      </div>
    </section>
  );
}
