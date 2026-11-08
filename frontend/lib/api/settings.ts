import type { components } from "./schema";
import { api } from "./client";
import { ApiError, requestError } from "./errors";

export type SettingItem = components["schemas"]["SettingItem"];
export type SettingsView = components["schemas"]["SettingsView"];
export type SystemStatus = components["schemas"]["SystemStatus"];
export type DiskReport = components["schemas"]["DiskReport"];
export type SourceDisk = components["schemas"]["SourceDisk"];
export type CleanupResult = components["schemas"]["CleanupResult"];

export const settingsKeys = { all: ["settings"] as const };
export const systemKeys = {
  status: ["system", "status"] as const,
  disk: ["system", "disk"] as const,
};

/** A rejected settings change: the API's message plus one message per invalid key. */
export class SettingsValidationError extends ApiError {
  constructor(
    message: string,
    readonly errors: Record<string, string>,
  ) {
    super(message, 422);
    this.name = "SettingsValidationError";
  }
}

function toError(status: number, body: unknown): ApiError {
  const b = body as { detail?: unknown; errors?: unknown } | null | undefined;
  if (status === 422 && b && typeof b.errors === "object" && b.errors !== null) {
    const detail = typeof b.detail === "string" ? b.detail : "Some settings are invalid.";
    return new SettingsValidationError(detail, b.errors as Record<string, string>);
  }
  return requestError(status, body);
}

export async function fetchSettings(): Promise<SettingsView> {
  const res = await api.GET("/api/settings");
  if (res.data === undefined) throw toError(res.response.status, res.error);
  return res.data;
}

export async function patchSettings(values: Record<string, unknown>): Promise<SettingsView> {
  const res = await api.PATCH("/api/settings", { body: { values } });
  if (res.data === undefined) throw toError(res.response.status, res.error);
  return res.data;
}

/** Reset one key, or every key when `key` is omitted. */
export async function resetSettings(key?: string): Promise<SettingsView> {
  const res = await api.POST("/api/settings/reset", { body: key ? { key } : null });
  if (res.data === undefined) throw toError(res.response.status, res.error);
  return res.data;
}

export async function fetchSystemStatus(): Promise<SystemStatus> {
  const res = await api.GET("/api/system/status");
  if (res.data === undefined) throw toError(res.response.status, res.error);
  return res.data;
}

export async function fetchDisk(): Promise<DiskReport> {
  const res = await api.GET("/api/system/disk");
  if (res.data === undefined) throw toError(res.response.status, res.error);
  return res.data;
}

export async function cleanupSource(sourceId: string, includeOldVersions: boolean): Promise<CleanupResult> {
  const res = await api.POST("/api/sources/{source_id}/cleanup", {
    params: { path: { source_id: sourceId } },
    body: { include_old_versions: includeOldVersions },
  });
  if (res.data === undefined) throw toError(res.response.status, res.error);
  return res.data;
}
