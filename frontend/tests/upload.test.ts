import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { UploadCancelledError, UploadError, uploadFile, type UploadState } from "@/lib/upload";

const ID = "11111111-1111-1111-1111-111111111111";

function state(received: number, total: number, chunk: number): UploadState {
  return {
    source_id: ID,
    status: "uploading",
    received_bytes: received,
    total_bytes: total,
    chunk_bytes: chunk,
  };
}
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

interface Call {
  url: string;
  method: string;
  size?: number;
}

/** Fake server: tracks received bytes; `script` can override a PUT response by call index. */
function makeServer(
  total: number,
  chunk: number,
  opts: { received?: number; script?: Record<number, () => Response | Promise<Response>> } = {},
) {
  let received = opts.received ?? 0;
  const calls: Call[] = [];
  let puts = 0;
  const fetchImpl = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = init?.method ?? "GET";
    if (method === "GET") {
      calls.push({ url, method });
      return json(state(received, total, chunk));
    }
    const body = init?.body as Blob;
    calls.push({ url, method, size: body.size });
    const idx = puts++;
    const scripted = opts.script?.[idx];
    if (scripted) return scripted();
    const offset = Number(new URL(url).searchParams.get("offset"));
    if (offset !== received) return json({ detail: "Offset mismatch", received_bytes: received }, 409);
    received += body.size;
    return json(state(received, total, chunk));
  });
  return { fetchImpl: fetchImpl as unknown as typeof fetch, calls };
}

const file = (size: number) => new Blob([new Uint8Array(size)]);
const sleep = vi.fn<(ms: number) => Promise<void>>(async () => undefined);

describe("uploadFile", () => {
  beforeEach(() => sleep.mockClear());

  it("sends sequential chunks with correct offsets and sizes", async () => {
    const { fetchImpl, calls } = makeServer(25, 10);
    const progress: number[] = [];
    const result = await uploadFile({
      file: file(25),
      sourceId: ID,
      fetchImpl,
      apiBaseUrl: "http://api",
      onProgress: (p) => progress.push(p.sentBytes),
    });
    expect(result.received_bytes).toBe(25);
    const puts = calls.filter((c) => c.method === "PUT");
    expect(puts.map((c) => c.size)).toEqual([10, 10, 5]);
    expect(puts.map((c) => new URL(c.url).searchParams.get("offset"))).toEqual(["0", "10", "20"]);
    expect(puts[0].url.startsWith(`http://api/api/sources/${ID}/upload?`)).toBe(true);
    expect(progress).toEqual([0, 10, 20, 25]);
  });

  it("resumes from the server's received bytes on start", async () => {
    const { fetchImpl, calls } = makeServer(25, 10, { received: 20 });
    await uploadFile({ file: file(25), sourceId: ID, fetchImpl, apiBaseUrl: "http://api" });
    const puts = calls.filter((c) => c.method === "PUT");
    expect(puts).toHaveLength(1);
    expect(new URL(puts[0].url).searchParams.get("offset")).toBe("20");
  });

  it("jumps to received_bytes after a 409", async () => {
    const { fetchImpl, calls } = makeServer(30, 10, {
      script: { 0: () => json({ detail: "Offset mismatch", received_bytes: 10 }, 409) },
    });
    // Server really only has 0 bytes, so after the scripted 409 pointing at 10 the next PUT gets another 409 back to 0.
    await uploadFile({ file: file(30), sourceId: ID, fetchImpl, apiBaseUrl: "http://api" });
    const offsets = calls
      .filter((c) => c.method === "PUT")
      .map((c) => new URL(c.url).searchParams.get("offset"));
    expect(offsets).toEqual(["0", "10", "0", "10", "20"]);
  });

  it("retries failed chunks with exponential backoff, then succeeds", async () => {
    const { fetchImpl, calls } = makeServer(10, 10, {
      script: {
        0: () => new Response("", { status: 503 }),
        1: () => Promise.reject(new TypeError("network")),
      },
    });
    await uploadFile({
      file: file(10),
      sourceId: ID,
      fetchImpl,
      apiBaseUrl: "http://api",
      sleep,
      backoffMs: 100,
    });
    expect(sleep.mock.calls.map((c) => c[0])).toEqual([100, 200]);
    expect(calls.filter((c) => c.method === "PUT")).toHaveLength(3);
  });

  it("gives up after maxRetries", async () => {
    const { fetchImpl } = makeServer(10, 10, {
      script: Object.fromEntries([0, 1, 2, 3, 4].map((i) => [i, () => new Response("", { status: 502 })])),
    });
    await expect(
      uploadFile({ file: file(10), sourceId: ID, fetchImpl, apiBaseUrl: "http://api", sleep, maxRetries: 2 }),
    ).rejects.toThrow(/after 2 retries/);
    expect(sleep).toHaveBeenCalledTimes(2);
  });

  it("does not retry client errors", async () => {
    const { fetchImpl } = makeServer(10, 10, { script: { 0: () => json({ detail: "Too large" }, 413) } });
    const err = await uploadFile({
      file: file(10),
      sourceId: ID,
      fetchImpl,
      apiBaseUrl: "http://api",
      sleep,
    }).catch((e) => e);
    expect(err).toBeInstanceOf(UploadError);
    expect(err.status).toBe(413);
    expect(err.message).toContain("Too large");
    expect(sleep).not.toHaveBeenCalled();
  });

  it("rejects when the file size differs from the registered size", async () => {
    const { fetchImpl } = makeServer(10, 10);
    await expect(
      uploadFile({ file: file(11), sourceId: ID, fetchImpl, apiBaseUrl: "http://api" }),
    ).rejects.toThrow(/size differs/);
  });

  it("aborts in-flight requests", async () => {
    const controller = new AbortController();
    const { fetchImpl } = makeServer(20, 10, {
      script: {
        0: () =>
          new Promise<Response>((_, reject) => {
            controller.signal.addEventListener("abort", () =>
              reject(new DOMException("aborted", "AbortError")),
            );
          }),
      },
    });
    const p = uploadFile({
      file: file(20),
      sourceId: ID,
      fetchImpl,
      apiBaseUrl: "http://api",
      signal: controller.signal,
    });
    await new Promise((r) => setTimeout(r, 0));
    controller.abort();
    await expect(p).rejects.toBeInstanceOf(UploadCancelledError);
  });
});

describe("uploadFile backoff with fake timers", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it("waits for the backoff delay and cancels during it", async () => {
    const controller = new AbortController();
    const { fetchImpl, calls } = makeServer(10, 10, {
      script: { 0: () => new Response("", { status: 500 }) },
    });
    const p = uploadFile({
      file: file(10),
      sourceId: ID,
      fetchImpl,
      apiBaseUrl: "http://api",
      signal: controller.signal,
      backoffMs: 1000,
    });
    const settled = vi.fn();
    p.then(settled, () => undefined);
    await vi.advanceTimersByTimeAsync(999);
    expect(calls.filter((c) => c.method === "PUT")).toHaveLength(1);
    await vi.advanceTimersByTimeAsync(1);
    await vi.advanceTimersByTimeAsync(0);
    expect(settled).toHaveBeenCalled();
    expect(calls.filter((c) => c.method === "PUT")).toHaveLength(2);

    const c2 = new AbortController();
    const s2 = makeServer(10, 10, { script: { 0: () => new Response("", { status: 500 }) } });
    const p2 = uploadFile({
      file: file(10),
      sourceId: ID,
      fetchImpl: s2.fetchImpl,
      apiBaseUrl: "http://api",
      signal: c2.signal,
    });
    const caught = p2.catch((e) => e);
    await vi.advanceTimersByTimeAsync(10);
    c2.abort();
    expect(await caught).toBeInstanceOf(UploadCancelledError);
  });
});
