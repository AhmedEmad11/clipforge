import type { components } from "./schema";
import { api } from "./client";
import { API_BASE_URL } from "./config";
import { requestError } from "./errors";

export type CampaignSummary = components["schemas"]["CampaignSummary"];
export type Campaign = components["schemas"]["CampaignOut"];
export type CampaignCreate = components["schemas"]["CampaignCreate"];
export type CampaignPatch = components["schemas"]["CampaignPatch"];
export type CampaignFile = components["schemas"]["CampaignFileOut"];
export type CampaignStatus = Campaign["status"];
export type Checklist = components["schemas"]["Checklist"];
export type ChecklistDraft = components["schemas"]["ChecklistDraftOut"];
export type WatermarkOut = components["schemas"]["WatermarkOut"];
export type WatermarkSettingsIn = components["schemas"]["WatermarkSettingsIn"];

export const campaignKeys = {
  all: ["campaigns"] as const,
  list: (status: CampaignStatus | null = null) => ["campaigns", "list", status] as const,
  detail: (id: string) => ["campaigns", "detail", id] as const,
  draft: (id: string, jobId: string | null) => ["campaigns", "draft", id, jobId] as const,
};

type Result<T> = { data?: T; error?: unknown; response: Response };

function unwrap<T>(res: Result<T>): T {
  if (res.data === undefined) throw requestError(res.response.status, res.error);
  return res.data;
}

function expectOk(res: { response: Response; error?: unknown }): void {
  if (!res.response.ok) throw requestError(res.response.status, res.error);
}

export async function fetchCampaigns(status: CampaignStatus | null = null): Promise<CampaignSummary[]> {
  return unwrap(await api.GET("/api/campaigns", { params: { query: { status } } })).items;
}

export async function fetchCampaign(id: string): Promise<Campaign> {
  return unwrap(await api.GET("/api/campaigns/{campaign_id}", { params: { path: { campaign_id: id } } }));
}

export async function createCampaign(body: CampaignCreate): Promise<Campaign> {
  return unwrap(await api.POST("/api/campaigns", { body }));
}

export async function updateCampaign(id: string, body: CampaignPatch): Promise<Campaign> {
  return unwrap(
    await api.PATCH("/api/campaigns/{campaign_id}", { params: { path: { campaign_id: id } }, body }),
  );
}

export async function deleteCampaign(id: string): Promise<void> {
  expectOk(await api.DELETE("/api/campaigns/{campaign_id}", { params: { path: { campaign_id: id } } }));
}

/** A raw-body upload: the file is the request body and the name goes in the query string. */
const rawBody = {
  bodySerializer: (b: unknown) => b as BodyInit,
  headers: { "Content-Type": "application/octet-stream" },
};

export async function uploadCampaignFile(id: string, file: File): Promise<CampaignFile> {
  return unwrap(
    await api.POST("/api/campaigns/{campaign_id}/files", {
      params: { path: { campaign_id: id }, query: { filename: file.name } },
      body: file as unknown as string,
      ...rawBody,
    }),
  );
}

export async function deleteCampaignFile(id: string, fileId: string): Promise<void> {
  expectOk(
    await api.DELETE("/api/campaigns/{campaign_id}/files/{file_id}", {
      params: { path: { campaign_id: id, file_id: fileId } },
    }),
  );
}

export async function uploadCampaignWatermark(id: string, file: File): Promise<Campaign> {
  return unwrap(
    await api.PUT("/api/campaigns/{campaign_id}/watermark", {
      params: { path: { campaign_id: id }, query: { filename: file.name } },
      body: file as unknown as string,
      ...rawBody,
    }),
  );
}

export async function updateCampaignWatermark(id: string, body: WatermarkSettingsIn): Promise<Campaign> {
  return unwrap(
    await api.PATCH("/api/campaigns/{campaign_id}/watermark", {
      params: { path: { campaign_id: id } },
      body,
    }),
  );
}

export async function deleteCampaignWatermark(id: string): Promise<Campaign> {
  return unwrap(
    await api.DELETE("/api/campaigns/{campaign_id}/watermark", { params: { path: { campaign_id: id } } }),
  );
}

export async function requestChecklistDraft(id: string): Promise<string> {
  return unwrap(
    await api.POST("/api/campaigns/{campaign_id}/checklist-draft", {
      params: { path: { campaign_id: id } },
    }),
  ).job_id;
}

export async function fetchChecklistDraft(id: string, jobId: string): Promise<ChecklistDraft> {
  return unwrap(
    await api.GET("/api/campaigns/{campaign_id}/checklist-draft/{job_id}", {
      params: { path: { campaign_id: id, job_id: jobId } },
    }),
  );
}

export function isDraftActive(d: Pick<ChecklistDraft, "status"> | undefined): boolean {
  return !d || d.status === "queued" || d.status === "running";
}

/** Absolute URL of an API path, with a cache-buster so a replaced image shows at once. */
export function apiHref(path: string | null | undefined, version?: string): string | undefined {
  if (!path) return undefined;
  const abs = /^https?:\/\//.test(path) ? path : `${API_BASE_URL}${path}`;
  if (!version) return abs;
  return `${abs}${abs.includes("?") ? "&" : "?"}v=${encodeURIComponent(version)}`;
}

export function campaignFileHref(file: CampaignFile, inline: boolean): string {
  const base = apiHref(file.download_url)!;
  return inline ? `${base}${base.includes("?") ? "&" : "?"}inline=true` : base;
}

/** Display text for a deadline (a date without time), e.g. "12 Nov 2026". */
export function formatDeadline(deadline: string | null): string {
  if (!deadline) return "No deadline";
  const [y, m, d] = deadline.split("-").map(Number);
  if (!y || !m || !d) return deadline;
  return new Date(Date.UTC(y, m - 1, d)).toLocaleDateString("en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  });
}
