import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createRef } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { TranscriptPanel, TranscriptView } from "@/components/source/transcript-viewer";
import { stageLabel } from "@/components/videos/status-badge";
import type { Transcript } from "@/lib/api/sources";

const transcript: Transcript = {
  language: "en",
  model: "small",
  segments: [
    {
      idx: 0,
      start_s: 0,
      end_s: 2,
      text: "Hello brave world",
      speaker: null,
      words: [
        { idx: 0, start_s: 0, end_s: 0.5, text: " Hello", prob: 0.99 },
        { idx: 1, start_s: 0.6, end_s: 1.2, text: " brave", prob: 0.3 },
        { idx: 2, start_s: 1.3, end_s: 2, text: " world", prob: 0.9 },
      ],
    },
    {
      idx: 1,
      start_s: 65,
      end_s: 67,
      text: "Hello again",
      speaker: null,
      words: [
        { idx: 3, start_s: 65, end_s: 66, text: " Hello", prob: 0.9 },
        { idx: 4, start_s: 66, end_s: 67, text: " again", prob: 0.9 },
      ],
    },
  ],
};

function setup(t: Transcript = transcript) {
  const video = document.createElement("video");
  const ref = createRef<HTMLVideoElement>();
  (ref as { current: HTMLVideoElement | null }).current = video;
  const play = vi.spyOn(video, "play").mockResolvedValue(undefined);
  render(<TranscriptView transcript={t} videoRef={ref} />);
  return { video, play };
}

beforeEach(() => {
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => undefined);
});

describe("TranscriptView", () => {
  it("seeks and plays when a word is clicked", async () => {
    const { video, play } = setup();
    await userEvent.click(screen.getByRole("button", { name: "brave" }));
    expect(video.currentTime).toBeCloseTo(0.6);
    expect(play).toHaveBeenCalled();
  });

  it("seeks to the segment start from its timestamp and formats it", async () => {
    const { video } = setup();
    await userEvent.click(screen.getByRole("button", { name: "Play from 1:05" }));
    expect(video.currentTime).toBe(65);
  });

  it("highlights the word being spoken", () => {
    const { video } = setup();
    video.currentTime = 1.0;
    act(() => {
      video.dispatchEvent(new Event("timeupdate"));
    });
    expect(screen.getByRole("button", { name: "brave" })).toHaveAttribute("data-active", "true");
  });

  it("marks low-confidence words with a tooltip", () => {
    setup();
    const brave = screen.getByRole("button", { name: "brave" });
    expect(brave).toHaveAttribute("data-low", "true");
    expect(brave).toHaveAttribute("title", "Low confidence (30%)");
    expect(screen.getByRole("button", { name: "world" })).not.toHaveAttribute("data-low");
  });

  it("shows an empty state when there is no speech", () => {
    setup({ language: "en", model: "small", segments: [] });
    expect(screen.getByText(/No speech was detected/)).toBeInTheDocument();
  });

  it("counts matches and jumps to the next with Enter", async () => {
    const { video } = setup();
    const input = screen.getByRole("searchbox", { name: "Search transcript" });
    await userEvent.type(input, "hello");
    expect(screen.getByTestId("match-count")).toHaveTextContent("1 of 2");
    await userEvent.type(input, "{Enter}");
    expect(screen.getByTestId("match-count")).toHaveTextContent("2 of 2");
    expect(video.currentTime).toBe(65);
  });
});

const arabic: Transcript = {
  language: "ar",
  model: "small",
  segments: [
    {
      idx: 0,
      start_s: 0,
      end_s: 3,
      text: "مرحبا بكم في القناة",
      speaker: null,
      words: [
        { idx: 0, start_s: 0, end_s: 1, text: " مرحبا", prob: 0.9 },
        { idx: 1, start_s: 1, end_s: 2, text: " بكم", prob: 0.9 },
        { idx: 2, start_s: 2, end_s: 3, text: " YouTube", prob: 0.9 },
      ],
    },
  ],
};

describe("TranscriptView right-to-left (FR-TRN-06)", () => {
  it("renders Arabic right to left with auto-direction segments and LTR timestamps", () => {
    setup(arabic);
    const region = screen.getByRole("region", { name: "Transcript" });
    expect(region).toHaveAttribute("dir", "rtl");
    expect(region).toHaveAttribute("lang", "ar");
    expect(screen.getByRole("button", { name: "مرحبا" }).parentElement).toHaveAttribute("dir", "auto");
    expect(screen.getByRole("button", { name: "Play from 0:00" })).toHaveAttribute("dir", "ltr");
  });

  it("keeps English transcripts left to right", () => {
    setup();
    const region = screen.getByRole("region", { name: "Transcript" });
    expect(region).toHaveAttribute("dir", "ltr");
    expect(region).toHaveAttribute("lang", "en");
  });

  it("searches Arabic text", async () => {
    setup(arabic);
    await userEvent.type(screen.getByRole("searchbox", { name: "Search transcript" }), "بكم");
    expect(screen.getByTestId("match-count")).toHaveTextContent("1 of 1");
  });

  it("moves to the next word with ArrowLeft in RTL and ArrowRight in LTR", async () => {
    setup(arabic);
    screen.getByRole("button", { name: "مرحبا" }).focus();
    await userEvent.keyboard("{ArrowLeft}");
    expect(screen.getByRole("button", { name: "بكم" })).toHaveFocus();
    await userEvent.keyboard("{ArrowRight}");
    expect(screen.getByRole("button", { name: "مرحبا" })).toHaveFocus();
  });

  it("keeps ArrowRight as forward for English", async () => {
    setup();
    screen.getAllByRole("button", { name: "Hello" })[0].focus();
    await userEvent.keyboard("{ArrowRight}");
    expect(screen.getByRole("button", { name: "brave" })).toHaveFocus();
  });
});

describe("TranscriptPanel", () => {
  it("shows the pending message until the Transcribe stage is done", () => {
    const qc = new QueryClient();
    render(
      <QueryClientProvider client={qc}>
        <TranscriptPanel sourceId="abc" stage={undefined} videoRef={createRef<HTMLVideoElement>()} />
      </QueryClientProvider>,
    );
    expect(
      screen.getByText("Transcript will appear when the Transcribe stage finishes."),
    ).toBeInTheDocument();
  });
});

describe("stageLabel", () => {
  it("humanizes the new stages", () => {
    expect(stageLabel("extract_audio")).toBe("Extract audio");
    expect(stageLabel("transcribe")).toBe("Transcribe");
  });
});

describe("Create clip from selection (FR-REV-07)", () => {
  it("selects a word range and creates a manual clip by time", async () => {
    const createManualClip = vi.fn().mockResolvedValue({});
    vi.resetModules();
    vi.doMock("@/lib/api/clips", async (orig) => ({
      ...(await orig<typeof import("@/lib/api/clips")>()),
      createManualClip: (...a: unknown[]) => createManualClip(...a),
    }));
    vi.doMock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
    const { TranscriptView: TV } = await import("@/components/source/transcript-viewer");
    const video = document.createElement("video");
    const ref = createRef<HTMLVideoElement>();
    (ref as { current: HTMLVideoElement | null }).current = video;
    const play = vi.spyOn(video, "play").mockResolvedValue(undefined);
    render(
      <QueryClientProvider client={new QueryClient()}>
        <TV transcript={transcript} videoRef={ref} sourceId="s1" />
      </QueryClientProvider>,
    );
    await userEvent.click(screen.getByRole("button", { name: "Select range for a clip" }));
    await userEvent.click(screen.getByRole("button", { name: "brave" }));
    expect(play).not.toHaveBeenCalled(); // selecting does not seek
    expect(screen.getByTestId("selection-summary")).toHaveTextContent("last word");
    await userEvent.click(screen.getAllByRole("button", { name: "Hello" })[1]);
    expect(screen.getByTestId("selection-summary")).toHaveTextContent("Selected 0:00–1:06");
    await userEvent.type(screen.getByLabelText("Clip title (optional)"), "My clip");
    await userEvent.click(screen.getByRole("button", { name: "Create clip from selection" }));
    await vi.waitFor(() =>
      expect(createManualClip).toHaveBeenCalledWith("s1", { start_s: 0.6, end_s: 66, title: "My clip" }),
    );
  });
});
