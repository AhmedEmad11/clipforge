import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const fetchCandidates = vi.fn();
const importCandidates = vi.fn();
const fetchSourceClips = vi.fn();
const retryVersion = vi.fn();
vi.mock("@/lib/api/clips", async (orig) => ({
  ...(await orig<typeof import("@/lib/api/clips")>()),
  fetchSourceClips: (...a: unknown[]) => fetchSourceClips(...a),
  retryVersion: (...a: unknown[]) => retryVersion(...a),
}));
vi.mock("next/link", () => ({ default: ({ children }: { children: React.ReactNode }) => <a>{children}</a> }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("@/lib/api/candidates", async (orig) => ({
  ...(await orig<typeof import("@/lib/api/candidates")>()),
  fetchCandidates: (...a: unknown[]) => fetchCandidates(...a),
  importCandidates: (...a: unknown[]) => importCandidates(...a),
}));

import { CandidatesSection } from "@/components/candidates/candidates-section";
import { ImportError, type Candidate } from "@/lib/api/candidates";
import type { StageRun } from "@/lib/api/sources";
import { detail, version } from "./fixtures-clips";

function stage(name: string, status: StageRun["status"], over: Partial<StageRun> = {}): StageRun {
  return {
    stage: name,
    status,
    attempts: 1,
    max_attempts: 2,
    progress: null,
    started_at: null,
    finished_at: status === "done" ? "2026-11-08T10:00:00Z" : null,
    error: null,
    output_ref: null,
    ...over,
  };
}

function cand(over: Partial<Candidate>): Candidate {
  return {
    id: "c1",
    source_id: "s1",
    origin: "gemma",
    model: "gemma4:12b",
    prompt_version: "highlights-v1",
    start_word_idx: 0,
    end_word_idx: 10,
    start_s: 65,
    end_s: 100,
    title: "First",
    hook: "You will not believe this",
    reason: "Strong opener",
    hook_strength: 8,
    self_contained: 7,
    payoff: 6,
    surprise: 9,
    llm_score: 0.75,
    loudness_score: 0.6,
    speech_rate_score: 0.5,
    agreement_bonus: 0,
    score: 71.4,
    kept: true,
    rank: 1,
    dropped_reason: null,
    created_at: "2026-11-08T10:00:00Z",
    ...over,
  };
}

const DONE = [
  stage("transcribe", "done"),
  stage("analyze_audio", "done"),
  stage("detect_highlights", "done"),
];

function makeVideo() {
  const video = document.createElement("video");
  let time = 0;
  Object.defineProperty(video, "currentTime", {
    get: () => time,
    set: (v: number) => {
      time = v;
      video.dispatchEvent(new Event("seeking"));
    },
  });
  // Playback progress: moves the clock without a seek.
  (video as unknown as { advance: (v: number) => void }).advance = (v) => {
    time = v;
    video.dispatchEvent(new Event("timeupdate"));
  };
  video.play = vi.fn(() => {
    video.dispatchEvent(new Event("play"));
    return Promise.resolve();
  });
  video.pause = vi.fn(() => {
    video.dispatchEvent(new Event("pause"));
  });
  return video;
}

function setup(stages: StageRun[] = DONE, video = makeVideo()) {
  const ref = { current: video };
  const onPlayingChange = vi.fn();
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <CandidatesSection
        sourceId="s1"
        stages={stages}
        videoRef={ref}
        hasVideo
        onPlayingChange={onPlayingChange}
      />
    </QueryClientProvider>,
  );
  return { video, onPlayingChange };
}

beforeEach(() => {
  fetchCandidates.mockReset();
  importCandidates.mockReset();
  fetchSourceClips.mockReset().mockResolvedValue([]);
  retryVersion.mockReset();
});

describe("CandidatesSection list (FR-HLT-04, FR-HLT-05)", () => {
  it("renders kept candidates in rank order with score, range, origin and agreement", async () => {
    fetchCandidates.mockResolvedValue([
      cand({
        id: "b",
        title: "Second",
        rank: 2,
        score: 60,
        origin: "claude_import",
        model: "claude",
        agreement_bonus: 10,
      }),
      cand({ id: "a", title: "First", rank: 1, score: 71.4 }),
      cand({ id: "d", title: "Gone", kept: false, rank: null, dropped_reason: "overlaps rank 1" }),
    ]);
    setup();
    const list = await screen.findByRole("list", { name: "Candidates" });
    const items = within(list).getAllByRole("listitem");
    expect(items).toHaveLength(2);
    expect(items[0]).toHaveTextContent("First");
    expect(items[0]).toHaveTextContent("71");
    expect(items[0]).toHaveTextContent("1:05–1:40");
    expect(items[0]).toHaveTextContent("35s");
    expect(items[0]).toHaveTextContent("Gemma");
    expect(items[0]).toHaveTextContent("“You will not believe this”");
    expect(items[1]).toHaveTextContent("Claude");
    expect(items[1]).toHaveTextContent("Agreement +10");
    expect(within(items[1]).getByText("Claude")).toHaveAttribute(
      "title",
      expect.stringContaining("model claude"),
    );
    expect(within(items[0]).getByText("Hook:")).toBeInTheDocument();
    expect(screen.queryByText("Gone")).not.toBeInTheDocument();
  });

  it("shows dropped candidates with reasons only when toggled", async () => {
    fetchCandidates.mockResolvedValue([
      cand({}),
      cand({ id: "d", title: "Gone", kept: false, rank: null, dropped_reason: "overlaps rank 1" }),
    ]);
    setup();
    const user = userEvent.setup();
    await screen.findByText("First");
    await user.click(screen.getByLabelText(/Show dropped/));
    expect(screen.getByText("Gone")).toBeInTheDocument();
    expect(screen.getByText("overlaps rank 1")).toBeInTheDocument();
  });
});

describe("play range", () => {
  it("seeks, plays, highlights, and pauses at the end", async () => {
    fetchCandidates.mockResolvedValue([cand({})]);
    const { video, onPlayingChange } = setup();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: /Play First/ }));
    expect(video.currentTime).toBe(65);
    expect(video.play).toHaveBeenCalled();
    expect(screen.getByTestId("candidate-c1")).toHaveAttribute("data-playing", "true");
    expect(onPlayingChange).toHaveBeenLastCalledWith({ id: "c1", start: 65, end: 100 });

    act(() => {
      video.currentTime = 80; // the user seeks elsewhere
    });
    // A seek away from the start clears the stop point, so it must not pause later.
    expect(screen.getByTestId("candidate-c1")).not.toHaveAttribute("data-playing");
    act(() => {
      video.currentTime = 101;
      video.dispatchEvent(new Event("timeupdate"));
    });
    expect(video.pause).not.toHaveBeenCalled();
  });

  it("pauses when playback reaches the end", async () => {
    fetchCandidates.mockResolvedValue([cand({})]);
    const { video } = setup();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: /Play First/ }));
    act(() => (video as unknown as { advance: (v: number) => void }).advance(100.2));
    expect(video.pause).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId("candidate-c1")).not.toHaveAttribute("data-playing");
  });
});

describe("states", () => {
  it("says candidates appear after detection, with progress, while it runs", async () => {
    fetchCandidates.mockResolvedValue([]);
    setup([stage("transcribe", "done"), stage("detect_highlights", "running", { progress: 0.5 })]);
    expect(await screen.findByText(/appear after the Detect highlights stage finishes/)).toBeInTheDocument();
    expect(screen.getByRole("progressbar", { name: "Detect highlights progress" })).toHaveAttribute(
      "aria-valuenow",
      "50",
    );
  });

  it("mentions Transcribe while there is no transcript yet", async () => {
    fetchCandidates.mockResolvedValue([]);
    setup([stage("transcribe", "running")]);
    expect(await screen.findByText(/Transcribe and Detect highlights/)).toBeInTheDocument();
  });

  it("names the failed stage and points to retry", async () => {
    fetchCandidates.mockResolvedValue([]);
    setup([
      stage("transcribe", "done"),
      stage("detect_highlights", "failed", { error: "Ollama unreachable" }),
    ]);
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Detect highlights stage failed: Ollama unreachable");
    expect(alert).toHaveTextContent("Retry stage");
  });

  it("explains an empty result after detection", async () => {
    fetchCandidates.mockResolvedValue([]);
    setup();
    expect(await screen.findByText(/No candidates were found/)).toBeInTheDocument();
  });

  it("shows a load error with a retry button", async () => {
    fetchCandidates.mockRejectedValue(new Error("boom"));
    setup();
    expect(await screen.findByRole("alert")).toHaveTextContent("Loading candidates failed");
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});

describe("Ask Claude (FR-HLT-10, FR-HLT-11)", () => {
  function file(text: string) {
    return new File([text], "answer.json", { type: "application/json" });
  }

  it("offers the bundle download as a link", async () => {
    fetchCandidates.mockResolvedValue([cand({})]);
    setup();
    const link = await screen.findByRole("link", { name: "Download prompt for Claude" });
    expect(link).toHaveAttribute("href", expect.stringMatching(/\/api\/sources\/s1\/claude-bundle$/));
    expect(link).toHaveAttribute("download");
    expect(screen.getByText(/replaces the previous Claude import/)).toBeInTheDocument();
  });

  it("imports a file, reports success and refreshes the list", async () => {
    fetchCandidates.mockResolvedValueOnce([cand({})]);
    importCandidates.mockResolvedValue([
      cand({}),
      cand({ id: "n", title: "Claude pick", origin: "claude_import", rank: 2 }),
    ]);
    setup();
    const user = userEvent.setup();
    await screen.findByText("First");
    fetchCandidates.mockResolvedValue([
      cand({}),
      cand({ id: "n", title: "Claude pick", origin: "claude_import", rank: 2 }),
    ]);
    await user.upload(screen.getByLabelText("Import Claude's answer"), file('{"candidates": []}'));
    expect(await screen.findByText("Imported 1 candidate; list updated.")).toBeInTheDocument();
    expect(importCandidates).toHaveBeenCalledWith("s1", '{"candidates": []}');
    expect(await screen.findByText("Claude pick")).toBeInTheDocument();
    expect(screen.getByTestId("import-result")).toHaveAttribute("aria-live", "polite");
  });

  it("lists validation errors on 422", async () => {
    fetchCandidates.mockResolvedValue([cand({})]);
    importCandidates.mockRejectedValue(
      new ImportError("Claude's answer is not valid.", 422, [
        "candidates[0].title: field required",
        "candidates[2].start_word: out of range",
      ]),
    );
    setup();
    const user = userEvent.setup();
    await screen.findByText("First");
    await user.upload(screen.getByLabelText("Import Claude's answer"), file("{}"));
    await waitFor(() => expect(screen.getByText("candidates[0].title: field required")).toBeInTheDocument());
    expect(screen.getByText("candidates[2].start_word: out of range")).toBeInTheDocument();
    expect(screen.getByText(/Nothing was changed/)).toBeInTheDocument();
  });

  it("explains a 409 as transcript not ready", async () => {
    fetchCandidates.mockResolvedValue([cand({})]);
    importCandidates.mockRejectedValue(new ImportError("no transcript", 409));
    setup();
    const user = userEvent.setup();
    await screen.findByText("First");
    await user.upload(screen.getByLabelText("Import Claude's answer"), file("{}"));
    expect(await screen.findByText(/transcript is not ready yet/)).toBeInTheDocument();
  });
});

describe("Rendered clips on candidates (FR-RND-08, NFR-U2)", () => {
  it("shows a lazy player for a rendered clip and a retry for a failed one", async () => {
    fetchCandidates.mockResolvedValue([
      cand({ id: "c1", title: "First" }),
      cand({ id: "c2", title: "Second", rank: 2 }),
    ]);
    const mk = (id: string, cand_id: string, over: object) => ({
      ...detail(id, { candidate_id: cand_id }),
      current_version: version({ id: `${id}-v`, clip_id: id, ...over }),
    });
    fetchSourceClips.mockResolvedValue([
      mk("k1", "c1", {}),
      mk("k2", "c2", { render_status: "failed", error: "ffmpeg exited 1", video_url: null }),
    ]);
    retryVersion.mockResolvedValue({});
    setup();
    const play = await screen.findByRole("button", { name: /Play Clip preview/ });
    expect(document.querySelectorAll("video")).toHaveLength(0); // not loaded until clicked
    await userEvent.click(play);
    expect(document.querySelectorAll("video")).toHaveLength(1);
    expect(await screen.findByRole("alert")).toHaveTextContent("Render failed: ffmpeg exited 1");
    await userEvent.click(screen.getByRole("button", { name: "Retry render" }));
    expect(retryVersion).toHaveBeenCalledWith("k2-v");
  });
});
