import type { components } from "./schema";
import { api } from "./client";
import { API_BASE_URL } from "./config";
import { requestError } from "./errors";

export type Candidate = components["schemas"]["CandidateOut"];

export const candidateKeys = {
  list: (sourceId: string, detectFinishedAt: string | null) =>
    ["sources", "candidates", sourceId, detectFinishedAt] as const,
};

/** Error from the import endpoint: carries the per-field messages of a 422. */
export class ImportError extends Error {
  constructor(
    message: string,
    readonly status: number | undefined,
    readonly errors: string[] = [],
  ) {
    super(message);
    this.name = "ImportError";
  }
}

/** Kept and dropped candidates in one request; the UI filters them. */
export async function fetchCandidates(sourceId: string): Promise<Candidate[]> {
  const res = await api.GET("/api/sources/{source_id}/candidates", {
    params: { path: { source_id: sourceId }, query: { all: true } },
  });
  if (res.data === undefined) throw requestError(res.response.status, res.error);
  return res.data;
}

export async function importCandidates(sourceId: string, content: string): Promise<Candidate[]> {
  const res = await api.POST("/api/sources/{source_id}/candidates/import", {
    params: { path: { source_id: sourceId } },
    body: { content },
  });
  if (res.data !== undefined) return res.data;
  const status = res.response.status;
  const body = res.error as { detail?: unknown; errors?: unknown } | undefined;
  if (status === 422 && body && Array.isArray(body.errors)) {
    throw new ImportError(
      typeof body.detail === "string" ? body.detail : "The file did not match the expected format.",
      status,
      body.errors.map(String),
    );
  }
  const e = requestError(status, res.error);
  throw new ImportError(e.message, status);
}

export function claudeBundleUrl(sourceId: string): string {
  return `${API_BASE_URL}/api/sources/${sourceId}/claude-bundle`;
}

export function splitCandidates(all: Candidate[]): { kept: Candidate[]; dropped: Candidate[] } {
  const kept = all
    .filter((c) => c.kept)
    .sort((a, b) => (a.rank ?? Number.MAX_SAFE_INTEGER) - (b.rank ?? Number.MAX_SAFE_INTEGER));
  const dropped = all.filter((c) => !c.kept).sort((a, b) => b.score - a.score);
  return { kept, dropped };
}

export const ORIGIN_LABELS: Record<string, string> = {
  gemma: "Gemma",
  claude_import: "Claude",
  manual: "Manual",
};
