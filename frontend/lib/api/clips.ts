import type { components } from "./schema";
import { api } from "./client";
import { API_BASE_URL } from "./config";
import { ApiError, requestError } from "./errors";

export type QueueClip = components["schemas"]["QueueClip"];
export type ClipPage = components["schemas"]["ClipPage"];
export type ClipDetail = components["schemas"]["ClipDetail"];
export type ClipOut = components["schemas"]["ClipOut"];
export type ClipVersion = components["schemas"]["ClipVersionOut"];
export type ClipStatus = ClipDetail["status"];
export type RenderStatus = ClipVersion["render_status"];
export type ClipContext = components["schemas"]["ClipContext"];
export type ContextWord = components["schemas"]["ContextWord"];
export type RecutRequest = components["schemas"]["RecutRequest"];
export type RenderOptions = components["schemas"]["RenderOptions"];
export type HookAlternatives = components["schemas"]["HookAlternativesOut"];
export type ManualClipRequest = components["schemas"]["ManualClipRequest"];
export type PostLink = components["schemas"]["PostLinkOut"];
export type PostLinkCreated = components["schemas"]["PostLinkCreated"];
export type PostLinkIn = components["schemas"]["PostLinkIn"];
export type PostLinkPatch = components["schemas"]["PostLinkPatch"];
export type Platform = PostLinkIn["platform"];
export type LogPage = components["schemas"]["LogPage"];
export type LogSource = components["schemas"]["LogSource"];
export type LogClip = components["schemas"]["LogClip"];
export type RuleResult = components["schemas"]["RuleResultOut"];
export type RuleChecks = components["schemas"]["RuleChecksOut"];
export type KeepBlocked = components["schemas"]["KeepBlocked"];

/** Keep refused because campaign checks fail; the owner may override with a reason (FR-CMP-10). */
export class KeepBlockedError extends ApiError {
  constructor(
    message: string,
    readonly failedRules: RuleResult[],
  ) {
    super(message, 409);
    this.name = "KeepBlockedError";
  }
}

export function isKeepBlockedBody(body: unknown): body is KeepBlocked {
  const b = body as Partial<KeepBlocked> | null | undefined;
  return !!b && b.code === "campaign_rules_failed" && Array.isArray(b.failed_rules);
}

export const CLIP_STATUSES: ClipStatus[] = ["to_review", "kept", "rejected", "posted"];
export const STATUS_LABELS: Record<ClipStatus, string> = {
  to_review: "To review",
  kept: "Kept",
  rejected: "Rejected",
  posted: "Posted",
};
export const PLATFORMS: Platform[] = ["tiktok", "youtube_shorts", "instagram_reels", "other"];
export const PLATFORM_LABELS: Record<Platform, string> = {
  tiktok: "TikTok",
  youtube_shorts: "YouTube Shorts",
  instagram_reels: "Instagram Reels",
  other: "Other",
};
export const RENDER_STATES: RenderStatus[] = ["queued", "running", "done", "failed"];
export const RENDER_LABELS: Record<RenderStatus, string> = {
  queued: "Queued",
  running: "Rendering",
  done: "Rendered",
  failed: "Failed",
};

export type QueueSort = "score" | "rank" | "newest" | "oldest";

export interface QueueFilters {
  sourceId: string | null;
  campaignId: string | null;
  statuses: ClipStatus[];
  renderStates: RenderStatus[];
  sort: QueueSort;
}

export const DEFAULT_FILTERS: QueueFilters = {
  sourceId: null,
  campaignId: null,
  statuses: ["to_review"],
  renderStates: [],
  sort: "score",
};

export const QUEUE_PAGE_SIZE = 50;

export const clipKeys = {
  all: ["clips"] as const,
  queue: (f: QueueFilters) => ["clips", "queue", f] as const,
  detail: (id: string) => ["clips", "detail", id] as const,
  context: (id: string, versionId: string | null) => ["clips", "context", id, versionId] as const,
  hooks: (id: string) => ["clips", "hooks", id] as const,
  bySource: (sourceId: string) => ["clips", "source", sourceId] as const,
  options: () => ["render-options"] as const,
  log: (sourceId: string | null, status: ClipStatus | null, campaignId: string | null = null) =>
    ["log", sourceId, status, campaignId] as const,
};

type Result<T> = { data?: T; error?: unknown; response: Response };

function unwrap<T>(res: Result<T>): T {
  if (res.data === undefined) throw requestError(res.response.status, res.error);
  return res.data;
}

/** Absolute URL for a path returned by the API (video_url, thumbnail_url). */
export function mediaHref(path: string | null | undefined): string | undefined {
  if (!path) return undefined;
  return /^https?:\/\//.test(path) ? path : `${API_BASE_URL}${path}`;
}

export async function fetchQueuePage(filters: QueueFilters, offset: number): Promise<ClipPage> {
  return unwrap(
    await api.GET("/api/clips", {
      params: {
        query: {
          source_id: filters.sourceId,
          campaign_id: filters.campaignId,
          status: filters.statuses.length ? filters.statuses : undefined,
          render_state: filters.renderStates.length ? filters.renderStates : undefined,
          sort: filters.sort,
          limit: QUEUE_PAGE_SIZE,
          offset,
        },
      },
    }),
  );
}

export async function fetchClip(id: string): Promise<ClipDetail> {
  return unwrap(await api.GET("/api/clips/{clip_id}", { params: { path: { clip_id: id } } }));
}

export async function fetchSourceClips(sourceId: string): Promise<ClipOut[]> {
  return unwrap(
    await api.GET("/api/sources/{source_id}/clips", { params: { path: { source_id: sourceId } } }),
  );
}

export async function patchClip(id: string, body: components["schemas"]["ClipPatch"]): Promise<ClipDetail> {
  const res = await api.PATCH("/api/clips/{clip_id}", { params: { path: { clip_id: id } }, body });
  if (res.data !== undefined) return res.data;
  if (res.response.status === 409 && isKeepBlockedBody(res.error)) {
    throw new KeepBlockedError(res.error.detail, res.error.failed_rules);
  }
  throw requestError(res.response.status, res.error);
}

export async function setManualChecks(
  versionId: string,
  checks: Record<string, boolean>,
): Promise<ClipVersion> {
  return unwrap(
    await api.PUT("/api/clip-versions/{version_id}/manual-checks", {
      params: { path: { version_id: versionId } },
      body: { checks },
    }),
  );
}

export async function recheckVersion(versionId: string): Promise<ClipVersion> {
  return unwrap(
    await api.POST("/api/clip-versions/{version_id}/rule-checks", {
      params: { path: { version_id: versionId } },
    }),
  );
}

export const OVERRIDE_REASON_MAX = 500;

export async function fetchClipContext(
  id: string,
  versionId: string | null,
  marginS = 15,
): Promise<ClipContext> {
  return unwrap(
    await api.GET("/api/clips/{clip_id}/context", {
      params: {
        path: { clip_id: id },
        query: { version_id: versionId ?? undefined, margin_s: marginS },
      },
    }),
  );
}

export async function recutClip(id: string, body: RecutRequest): Promise<ClipVersion> {
  return unwrap(await api.POST("/api/clips/{clip_id}/versions", { params: { path: { clip_id: id } }, body }));
}

export async function retryVersion(versionId: string): Promise<ClipVersion> {
  return unwrap(
    await api.POST("/api/clip-versions/{version_id}/retry", {
      params: { path: { version_id: versionId } },
    }),
  );
}

export async function deleteVersion(versionId: string): Promise<void> {
  const res = await api.DELETE("/api/clip-versions/{version_id}", {
    params: { path: { version_id: versionId } },
  });
  if (!res.response.ok) throw requestError(res.response.status, res.error);
}

export async function fetchRenderOptions(): Promise<RenderOptions> {
  return unwrap(await api.GET("/api/render/options"));
}

export async function requestHookAlternatives(id: string): Promise<HookAlternatives> {
  return unwrap(
    await api.POST("/api/clips/{clip_id}/hook-alternatives", { params: { path: { clip_id: id } } }),
  );
}

export async function fetchHookAlternatives(id: string): Promise<HookAlternatives> {
  return unwrap(
    await api.GET("/api/clips/{clip_id}/hook-alternatives", { params: { path: { clip_id: id } } }),
  );
}

export async function createManualClip(sourceId: string, body: ManualClipRequest): Promise<ClipDetail> {
  return unwrap(
    await api.POST("/api/sources/{source_id}/clips", { params: { path: { source_id: sourceId } }, body }),
  );
}

export async function addPostLink(clipId: string, body: PostLinkIn): Promise<PostLinkCreated> {
  return unwrap(
    await api.POST("/api/clips/{clip_id}/post-links", { params: { path: { clip_id: clipId } }, body }),
  );
}

export async function updatePostLink(linkId: string, body: PostLinkPatch): Promise<PostLink> {
  return unwrap(
    await api.PATCH("/api/post-links/{link_id}", { params: { path: { link_id: linkId } }, body }),
  );
}

export async function deletePostLink(linkId: string): Promise<void> {
  const res = await api.DELETE("/api/post-links/{link_id}", { params: { path: { link_id: linkId } } });
  if (!res.response.ok) throw requestError(res.response.status, res.error);
}

export async function fetchLog(
  sourceId: string | null,
  status: ClipStatus | null,
  offset: number,
  limit = 20,
  campaignId: string | null = null,
): Promise<LogPage> {
  return unwrap(
    await api.GET("/api/log", {
      params: { query: { source_id: sourceId, campaign_id: campaignId, status, limit, offset } },
    }),
  );
}

export function downloadUrl(clipId: string, versionId?: string | null): string {
  const q = versionId ? `?version_id=${encodeURIComponent(versionId)}` : "";
  return `${API_BASE_URL}/api/clips/${clipId}/download${q}`;
}

/** ZIP of explicit clips, or of a source's clips with a status (default kept). */
export function zipUrl(sel: { clipIds?: string[]; sourceId?: string; status?: ClipStatus }): string {
  const q = new URLSearchParams();
  if (sel.clipIds?.length) {
    for (const id of sel.clipIds) q.append("clip_id", id);
  } else if (sel.sourceId) {
    q.set("source_id", sel.sourceId);
    q.set("status", sel.status ?? "kept");
  }
  return `${API_BASE_URL}/api/clips/download.zip?${q.toString()}`;
}

export function isRenderActive(v: Pick<ClipVersion, "render_status"> | null | undefined): boolean {
  return !!v && (v.render_status === "queued" || v.render_status === "running");
}

export function clipTitle(c: { title: string | null }): string {
  return c.title?.trim() || "Untitled clip";
}

/** Latest version (highest number): the base of a re-cut. */
export function latestVersion(c: Pick<ClipDetail, "versions">): ClipVersion | null {
  return c.versions.reduce<ClipVersion | null>((a, v) => (!a || v.version > a.version ? v : a), null);
}
