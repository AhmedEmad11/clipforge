import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { SystemPanel } from "@/components/system/system-panel";
import { ApiError } from "@/lib/api/errors";
import type { DiskReport, SystemStatus } from "@/lib/api/settings";

const cleanup = vi.fn();
const status: SystemStatus = {
  status: "degraded",
  version: "0.1.0",
  checks: {
    database: { ok: true },
    redis: { ok: true },
    ollama: { ok: true },
  },
  queues: [
    { name: "default", queued: 0, running: 1, workers: 1 },
    { name: "gpu", queued: 3, running: 0, workers: 0 },
  ],
  disk: { path: "/data", total_bytes: 1024 ** 4, free_bytes: 1024 ** 4 / 2 },
  ollama: { reachable: true, url: "http://h:11434", model: "gemma4:12b", model_present: false, detail: null },
  warnings: ["Only 4.0 GB free on the media volume."],
};
const bd = {
  original_bytes: 0,
  audio_bytes: 0,
  signals_bytes: 0,
  renders_bytes: 0,
  other_bytes: 0,
  total_bytes: 0,
};
const disk: DiskReport = {
  volume: { path: "/data", total_bytes: 100, used_bytes: 50, free_bytes: 50 },
  totals: bd,
  output_bytes: 2048,
  sources: [
    {
      ...bd,
      source_id: "s1",
      name: "talk.mp4",
      original_bytes: 5 * 1024 ** 3,
      audio_bytes: 300 * 1024 ** 2,
      total_bytes: 6 * 1024 ** 3,
      old_versions_bytes: 20 * 1024 ** 2,
      reclaimable_bytes: 320 * 1024 ** 2,
    },
  ],
};

vi.mock("@/lib/api/settings", async (orig) => {
  const real = await orig<typeof import("@/lib/api/settings")>();
  return {
    ...real,
    fetchSystemStatus: async () => status,
    fetchDisk: async () => disk,
    cleanupSource: async (id: string, inc: boolean) => {
      const out = cleanup(id, inc);
      if (out instanceof Error) throw out;
      return out;
    },
  };
});
vi.mock("@/lib/api/queries", () => ({
  enqueuePing: vi.fn(),
  fetchJob: vi.fn(),
}));

function setup() {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <SystemPanel />
    </QueryClientProvider>,
  );
}

describe("SystemPanel", () => {
  beforeEach(() => cleanup.mockReset());

  it("renders queues, warnings, ollama model state and disk", async () => {
    setup();
    const gpu = await screen.findByTestId("queue-gpu");
    expect(within(gpu).getByText(/No worker/)).toBeInTheDocument();
    expect(within(screen.getByTestId("queue-default")).getByText("OK")).toBeInTheDocument();
    expect(screen.getByTestId("system-warnings")).toHaveTextContent("Only 4.0 GB free");
    expect(screen.getByTestId("ollama-model")).toHaveTextContent("ollama pull gemma4:12b");
    expect(screen.getByRole("progressbar", { name: "Media volume used" })).toHaveAttribute(
      "aria-valuenow",
      "50",
    );
    const row = await screen.findByTestId("disk-s1");
    expect(within(row).getByText("5.0 GB")).toBeInTheDocument();
    expect(within(row).getByText("320 MB")).toBeInTheDocument();
  });

  it("cleans up audio and shows freed bytes", async () => {
    const user = userEvent.setup();
    cleanup.mockResolvedValue({
      source_id: "s1",
      freed_bytes: 300 * 1024 ** 2,
      removed_audio: true,
      removed_versions: 0,
      notes: [],
    });
    setup();
    await user.click(await screen.findByRole("button", { name: "Clean up talk.mp4" }));
    await waitFor(() => expect(cleanup).toHaveBeenCalledWith("s1", false));
    expect(await screen.findByTestId("outcome-s1")).toHaveTextContent("Freed 300 MB");
  });

  it("requires confirmation before deleting old versions", async () => {
    const user = userEvent.setup();
    cleanup.mockResolvedValue({
      source_id: "s1",
      freed_bytes: 1024,
      removed_audio: false,
      removed_versions: 2,
      notes: [],
    });
    setup();
    await user.click(await screen.findByRole("button", { name: /Also delete old clip versions/ }));
    expect(cleanup).not.toHaveBeenCalled();
    expect(await screen.findByText(/never touches the original video/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Delete old versions" }));
    await waitFor(() => expect(cleanup).toHaveBeenCalledWith("s1", true));
    expect(await screen.findByTestId("outcome-s1")).toHaveTextContent("removed 2 old versions");
  });

  it("shows the API message on 409", async () => {
    const user = userEvent.setup();
    cleanup.mockReturnValue(new ApiError("Source is busy: a render is running. Wait for it to finish.", 409));
    setup();
    await user.click(await screen.findByRole("button", { name: "Clean up talk.mp4" }));
    const out = await screen.findByTestId("outcome-s1");
    expect(out).toHaveTextContent("Source is busy: a render is running");
    expect(out).toHaveTextContent("Nothing was deleted");
  });
});
