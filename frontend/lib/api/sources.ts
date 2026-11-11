import type { components } from "./schema";
import { api } from "./client";
import { API_BASE_URL } from "./config";
import { requestError } from "./errors";
import { rawBody } from "./raw-body";
import type { SourceLanguage } from "@/lib/language";

export type SourceSummary = components["schemas"]["SourceSummary"];
export type SourceDetail = components["schemas"]["SourceDetail"];
export type StageRun = components["schemas"]["StageRunOut"];
export type PermissionType = components["schemas"]["PermissionType"];
export type UploadCreate = components["schemas"]["UploadCreate"];
export type UrlSourceCreate = components["schemas"]["UrlSourceCreate"];
export type Transcript = components["schemas"]["TranscriptOut"];
export type SourcePatch = components["schemas"]["SourcePatch"];
export type WatermarkMode = SourceDetail["watermark_mode"];
export type UploadState = components["schemas"]["UploadState"];

export const sourceKeys = {
  all: ["sources"] as const,
  list: () => ["sources", "list"] as const,
  detail: (id: string) => ["sources", "detail", id] as const,
  transcript: (id: string, version: string | null) => ["sources", "transcript", id, version] as const,
};

type Result<T> = { data?: T; error?: unknown; response: Response };

function unwrap<T>(res: Result<T>): T {
  if (res.data === undefined) throw requestError(res.response.status, res.error);
  return res.data;
}

export async function fetchSources() {
  return unwrap(await api.GET("/api/sources")).items;
}

export async function fetchSource(id: string) {
  return unwrap(await api.GET("/api/sources/{source_id}", { params: { path: { source_id: id } } }));
}

export async function fetchTranscript(id: string) {
  return unwrap(
    await api.GET("/api/sources/{source_id}/transcript", { params: { path: { source_id: id } } }),
  );
}

export function mediaUrl(id: string): string {
  return `${API_BASE_URL}/api/sources/${id}/media`;
}

export async function createUpload(body: UploadCreate) {
  return unwrap(await api.POST("/api/sources/uploads", { body }));
}

export async function completeUpload(id: string) {
  return unwrap(
    await api.POST("/api/sources/{source_id}/upload/complete", { params: { path: { source_id: id } } }),
  );
}

export async function createUrlSource(body: UrlSourceCreate) {
  return unwrap(await api.POST("/api/sources", { body }));
}

export async function retryStage(id: string, stage: string) {
  return unwrap(
    await api.POST("/api/sources/{source_id}/stages/{stage}/retry", {
      params: { path: { source_id: id, stage } },
    }),
  );
}

export async function setSourceLanguage(id: string, language: SourceLanguage) {
  return unwrap(
    await api.PUT("/api/sources/{source_id}/language", {
      params: { path: { source_id: id } },
      body: { language },
    }),
  );
}

export async function updateSource(id: string, body: SourcePatch) {
  return unwrap(await api.PATCH("/api/sources/{source_id}", { params: { path: { source_id: id } }, body }));
}

export async function uploadSourceWatermark(id: string, file: File) {
  return unwrap(
    await api.PUT("/api/sources/{source_id}/watermark", {
      params: { path: { source_id: id }, query: { filename: file.name } },
      body: file as unknown as string,
      ...rawBody,
    }),
  );
}

export async function deleteSourceWatermark(id: string) {
  return unwrap(
    await api.DELETE("/api/sources/{source_id}/watermark", { params: { path: { source_id: id } } }),
  );
}

export async function deleteSource(id: string): Promise<void> {
  const res = await api.DELETE("/api/sources/{source_id}", { params: { path: { source_id: id } } });
  if (!res.response.ok) throw requestError(res.response.status, res.error);
}

const ACTIVE_SOURCE = new Set(["uploading", "downloading", "processing"]);
const ACTIVE_STAGE = new Set(["queued", "running"]);

/** True while the list/detail should keep polling. */
export function isSourceActive(s: Pick<SourceSummary, "status" | "current_stage_status">): boolean {
  return (
    ACTIVE_SOURCE.has(s.status) || (!!s.current_stage_status && ACTIVE_STAGE.has(s.current_stage_status))
  );
}

export function hasActiveStage(stages: Pick<StageRun, "status">[]): boolean {
  return stages.some((s) => ACTIVE_STAGE.has(s.status));
}

export function sourceName(s: Pick<SourceSummary, "original_filename" | "url" | "id">): string {
  return s.original_filename || s.url || s.id;
}
