import type { components } from "@/lib/api/schema";

import { API_BASE_URL } from "@/lib/api/config";

export type UploadState = components["schemas"]["UploadState"];
export type OffsetConflict = components["schemas"]["OffsetConflict"];

export interface UploadProgress {
  sentBytes: number;
  totalBytes: number;
  bytesPerSecond: number;
}

export class UploadError extends Error {
  constructor(
    message: string,
    readonly status?: number,
  ) {
    super(message);
    this.name = "UploadError";
  }
}

export class UploadCancelledError extends Error {
  constructor() {
    super("Upload canceled.");
    this.name = "UploadCancelledError";
  }
}

export interface UploadParams {
  file: Blob;
  sourceId: string;
  signal?: AbortSignal;
  onProgress?: (p: UploadProgress) => void;
  fetchImpl?: typeof fetch;
  apiBaseUrl?: string;
  /** Retries per chunk for network errors and 5xx responses. */
  maxRetries?: number;
  /** First backoff delay; doubles on each retry. */
  backoffMs?: number;
  sleep?: (ms: number, signal?: AbortSignal) => Promise<void>;
  now?: () => number;
}

const MAX_CONSECUTIVE_CONFLICTS = 5;

export function abortableSleep(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) return reject(new UploadCancelledError());
    const timer = setTimeout(() => {
      signal?.removeEventListener("abort", onAbort);
      resolve();
    }, ms);
    const onAbort = () => {
      clearTimeout(timer);
      reject(new UploadCancelledError());
    };
    signal?.addEventListener("abort", onAbort, { once: true });
  });
}

async function readDetail(res: Response): Promise<string> {
  try {
    const body = (await res.json()) as { detail?: unknown };
    if (typeof body.detail === "string") return body.detail;
  } catch {
    // not JSON
  }
  return `HTTP ${res.status}`;
}

/**
 * Upload `file` in sequential chunks, resuming from whatever the server has already received.
 * Calling it again with the same sourceId after a failure resumes the upload.
 * Never reads the whole file into memory: each chunk is a `file.slice`.
 */
export async function uploadFile(params: UploadParams): Promise<UploadState> {
  const {
    file,
    sourceId,
    signal,
    onProgress,
    fetchImpl = (...args) => fetch(...args),
    apiBaseUrl = API_BASE_URL,
    maxRetries = 3,
    backoffMs = 1000,
    sleep = abortableSleep,
    now = () => Date.now(),
  } = params;
  const url = `${apiBaseUrl}/api/sources/${sourceId}/upload`;

  const throwIfAborted = () => {
    if (signal?.aborted) throw new UploadCancelledError();
  };
  const isAbort = (e: unknown) => signal?.aborted || (e instanceof DOMException && e.name === "AbortError");

  throwIfAborted();
  let state: UploadState;
  try {
    const res = await fetchImpl(url, { method: "GET", signal });
    if (!res.ok)
      throw new UploadError(`Could not read the upload state: ${await readDetail(res)}`, res.status);
    state = (await res.json()) as UploadState;
  } catch (e) {
    if (isAbort(e)) throw new UploadCancelledError();
    if (e instanceof UploadError) throw e;
    throw new UploadError("Upload failed: the API is unreachable. Run `make up`, then resume the upload.");
  }

  const total = state.total_bytes;
  const chunk = state.chunk_bytes;
  if (file.size !== total) {
    throw new UploadError(
      "Upload failed: the selected file size differs from the registered upload. Discard it and add the video again.",
    );
  }

  let offset = state.received_bytes;
  const startOffset = offset;
  const startedAt = now();
  let failures = 0;
  let conflicts = 0;

  const report = () => {
    const elapsed = Math.max((now() - startedAt) / 1000, 0.001);
    onProgress?.({ sentBytes: offset, totalBytes: total, bytesPerSecond: (offset - startOffset) / elapsed });
  };
  report();

  while (offset < total) {
    throwIfAborted();
    const end = Math.min(offset + chunk, total);
    let res: Response | null = null;
    try {
      res = await fetchImpl(`${url}?offset=${offset}`, {
        method: "PUT",
        headers: { "Content-Type": "application/octet-stream" },
        body: file.slice(offset, end),
        signal,
      });
    } catch (e) {
      if (isAbort(e)) throw new UploadCancelledError();
    }

    if (res && res.ok) {
      state = (await res.json()) as UploadState;
      offset = state.received_bytes;
      failures = 0;
      conflicts = 0;
      report();
      continue;
    }

    if (res && res.status === 409) {
      conflicts += 1;
      if (conflicts > MAX_CONSECUTIVE_CONFLICTS) {
        throw new UploadError(
          "Upload failed: the server and browser disagree about the upload position. Discard it and try again.",
          409,
        );
      }
      const body = (await res.json().catch(() => null)) as Partial<OffsetConflict> | null;
      if (typeof body?.received_bytes !== "number") {
        throw new UploadError("Upload failed: offset conflict without a resume position.", 409);
      }
      offset = body.received_bytes;
      report();
      continue;
    }

    if (res && res.status < 500) {
      throw new UploadError(`Upload failed: ${await readDetail(res)}`, res.status);
    }

    // Network error or 5xx: retry the same chunk with exponential backoff.
    failures += 1;
    if (failures > maxRetries) {
      const why = res ? `the server returned HTTP ${res.status}` : "the API is unreachable";
      throw new UploadError(
        `Upload failed after ${maxRetries} retries: ${why}. Check \`make up\`, then resume the upload.`,
        res?.status,
      );
    }
    await sleep(backoffMs * 2 ** (failures - 1), signal);
  }

  return state;
}
