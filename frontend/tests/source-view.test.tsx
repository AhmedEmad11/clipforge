import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("next/link", () => ({ default: ({ children }: { children: React.ReactNode }) => <a>{children}</a> }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("@/components/source/transcript-viewer", () => ({ TranscriptPanel: () => null }));

const fetchSource = vi.fn();
const setSourceLanguage = vi.fn();
vi.mock("@/lib/api/sources", async (orig) => ({
  ...(await orig<typeof import("@/lib/api/sources")>()),
  fetchSource: (...args: unknown[]) => fetchSource(...args),
  setSourceLanguage: (...args: unknown[]) => setSourceLanguage(...args),
}));

import { SourceView } from "@/components/source/source-view";
import type { SourceDetail, StageRun } from "@/lib/api/sources";

function run(stage: string, status: StageRun["status"]): StageRun {
  return {
    stage,
    status,
    attempts: 1,
    max_attempts: 2,
    progress: null,
    started_at: null,
    finished_at: null,
    error: null,
    output_ref: null,
  };
}

function detail(over: Partial<SourceDetail>): SourceDetail {
  return {
    id: "s1",
    origin: "upload",
    url: null,
    original_filename: "clip.mp4",
    status: "ready",
    permission_type: "own_content",
    language: "en",
    campaign_id: null,
    campaign_name: null,
    watermark_mode: "campaign",
    custom_watermark: {
      present: false,
      filename: null,
      url: null,
      settings: { position: "bottom_right", width_pct: 20, opacity: 0.85, margin_px: 40 },
    },
    size_bytes: 10,
    duration_s: 5,
    width: 1920,
    height: 1080,
    created_at: "2026-11-07T10:00:00Z",
    current_stage: "transcribe",
    current_stage_status: "done",
    current_stage_progress: null,
    error: null,
    disk_usage_bytes: 10,
    permission_note: "mine",
    file_path: "sources/s1/original.mp4",
    fps: 30,
    video_codec: "h264",
    audio_codec: "aac",
    updated_at: "2026-11-07T10:00:00Z",
    stages: [run("probe", "done"), run("extract_audio", "done"), run("transcribe", "done")],
    ...over,
  };
}

function setup() {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <SourceView id="s1" />
    </QueryClientProvider>,
  );
}

describe("SourceView language (FR-TRN-07)", () => {
  beforeEach(() => {
    fetchSource.mockReset();
    setSourceLanguage.mockReset();
  });

  it("confirms before re-transcribing, then calls the endpoint", async () => {
    fetchSource.mockResolvedValue(detail({}));
    setSourceLanguage.mockResolvedValue(
      detail({ language: "ar", stages: [run("probe", "done"), run("transcribe", "queued")] }),
    );
    setup();
    const user = userEvent.setup();
    const select = await screen.findByLabelText("Spoken language");
    expect(select).toHaveValue("en");

    await user.selectOptions(select, "ar");
    expect(await screen.findByText("Re-transcribe in Arabic?")).toBeInTheDocument();
    expect(screen.getByText("The current transcript will be replaced.")).toBeInTheDocument();
    expect(setSourceLanguage).not.toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: "Re-transcribe" }));
    expect(setSourceLanguage).toHaveBeenCalledWith("s1", "ar");
    expect(await screen.findByLabelText("Spoken language")).toHaveValue("ar");
  });

  it("does nothing when the confirmation is canceled", async () => {
    fetchSource.mockResolvedValue(detail({}));
    setup();
    const user = userEvent.setup();
    await user.selectOptions(await screen.findByLabelText("Spoken language"), "ar");
    await user.click(await screen.findByRole("button", { name: "Cancel" }));
    expect(setSourceLanguage).not.toHaveBeenCalled();
    expect(screen.getByLabelText("Spoken language")).toHaveValue("en");
  });

  it("saves directly when transcription has not started", async () => {
    fetchSource.mockResolvedValue(
      detail({ status: "processing", stages: [run("probe", "done")], current_stage: "probe" }),
    );
    setSourceLanguage.mockResolvedValue(detail({ language: "ar", stages: [run("probe", "done")] }));
    setup();
    const user = userEvent.setup();
    await user.selectOptions(await screen.findByLabelText("Spoken language"), "ar");
    expect(setSourceLanguage).toHaveBeenCalledWith("s1", "ar");
    expect(screen.queryByText("Re-transcribe in Arabic?")).not.toBeInTheDocument();
  });

  it("is disabled while a stage is running", async () => {
    fetchSource.mockResolvedValue(
      detail({ status: "processing", stages: [run("probe", "done"), run("transcribe", "running")] }),
    );
    setup();
    expect(await screen.findByLabelText("Spoken language")).toBeDisabled();
  });
});
