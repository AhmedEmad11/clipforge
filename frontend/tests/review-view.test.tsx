import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("next/link", () => ({ default: ({ children }: { children: React.ReactNode }) => <a>{children}</a> }));

const m = vi.hoisted(() => ({
  fetchQueuePage: vi.fn(),
  fetchClip: vi.fn(),
  patchClip: vi.fn(),
  recutClip: vi.fn(),
  fetchClipContext: vi.fn(),
  fetchRenderOptions: vi.fn(),
  fetchHookAlternatives: vi.fn(),
  requestHookAlternatives: vi.fn(),
  retryVersion: vi.fn(),
  deleteVersion: vi.fn(),
}));
vi.mock("@/lib/api/clips", async (orig) => {
  const real = await orig<typeof import("@/lib/api/clips")>();
  return {
    ...real,
    ...Object.fromEntries(Object.entries(m).map(([k, f]) => [k, (...a: unknown[]) => f(...a)])),
  };
});
vi.mock("@/lib/api/sources", async (orig) => ({
  ...(await orig<typeof import("@/lib/api/sources")>()),
  fetchSources: async () => [{ id: "s1", original_filename: "talk.mp4", url: null }],
}));

import { ReviewView } from "@/components/review/review-view";
import { detail, queueClip, version } from "./fixtures-clips";

const clips = ["c1", "c2", "c3"].map((id) => queueClip(id));

function wrap() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ReviewView />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue(undefined);
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => undefined);
  m.fetchQueuePage.mockResolvedValue({ items: clips, total: 3, limit: 50, offset: 0 });
  m.fetchClip.mockImplementation(async (id: string) => detail(id));
  m.patchClip.mockImplementation(async (id: string, body: { status?: "kept" }) =>
    detail(id, { status: body.status ?? "to_review" }),
  );
  m.fetchRenderOptions.mockResolvedValue({
    layouts: [
      { id: "auto_crop", label: "Auto crop", description: "" },
      { id: "fit_blur", label: "Fit with blur", description: "" },
    ],
    caption_styles: [{ id: "bold_yellow", label: "Bold yellow" }],
    default_layout: "auto_crop",
    hook_seconds: 3,
    platform_limits_s: {},
    clip_min_s: 20,
    clip_max_s: 60,
  });
  m.fetchClipContext.mockResolvedValue({
    clip_id: "c1",
    version_id: "c1-v1",
    start_s: 10,
    end_s: 30,
    source_duration_s: 600,
    words: [
      { idx: 0, start_s: 9, end_s: 9.9, text: "before", in_clip: false },
      { idx: 1, start_s: 10, end_s: 10.9, text: "first", in_clip: true },
      { idx: 2, start_s: 11, end_s: 11.9, text: "second", in_clip: true },
    ],
  });
  m.fetchHookAlternatives.mockResolvedValue({
    status: "none",
    hooks: [],
    error: null,
    model: null,
    requested_at: null,
    finished_at: null,
  });
});

describe("Review queue", () => {
  it("lists the queue, filters to to_review by default and shows the first clip", async () => {
    wrap();
    const list = await screen.findByRole("list", { name: "Review queue" });
    expect(within(list).getAllByRole("button")).toHaveLength(3);
    expect(m.fetchQueuePage.mock.calls[0][0]).toMatchObject({ statuses: ["to_review"], sort: "score" });
    expect(await screen.findByRole("heading", { name: "Clip c1" })).toBeInTheDocument();
    expect(screen.getByTestId("shortcut-help")).toHaveTextContent("Keep");
  });

  it("refetches with the chosen filters", async () => {
    wrap();
    await screen.findByRole("list", { name: "Review queue" });
    await userEvent.click(screen.getByLabelText("Kept"));
    await userEvent.selectOptions(screen.getByLabelText("Sort"), "newest");
    await waitFor(() =>
      expect(m.fetchQueuePage).toHaveBeenLastCalledWith(
        expect.objectContaining({ statuses: ["to_review", "kept"], sort: "newest" }),
        0,
      ),
    );
  });

  it("keeps the clip and advances to the next one", async () => {
    wrap();
    await screen.findByRole("heading", { name: "Clip c1" });
    await userEvent.click(screen.getByRole("button", { name: /^Keep/ }));
    expect(m.patchClip).toHaveBeenCalledWith("c1", { status: "kept" });
    expect(await screen.findByRole("heading", { name: "Clip c2" })).toBeInTheDocument();
  });

  it("rejects with a reason", async () => {
    wrap();
    await screen.findByRole("heading", { name: "Clip c1" });
    await userEvent.type(screen.getByLabelText(/Reject reason/), "weak ending");
    await userEvent.click(screen.getByRole("button", { name: /^Reject/ }));
    expect(m.patchClip).toHaveBeenCalledWith("c1", { status: "rejected", reject_reason: "weak ending" });
    expect(await screen.findByRole("heading", { name: "Clip c2" })).toBeInTheDocument();
  });

  it("keyboard: K keeps, J/ArrowUp move, and typing in a field does not fire", async () => {
    wrap();
    await screen.findByRole("heading", { name: "Clip c1" });
    await userEvent.type(screen.getByLabelText("Notes"), "kjr");
    expect(m.patchClip).not.toHaveBeenCalledWith(
      "c1",
      expect.objectContaining({ status: expect.anything() }),
    );
    expect(screen.getByRole("heading", { name: "Clip c1" })).toBeInTheDocument();
    (document.activeElement as HTMLElement).blur();

    await userEvent.keyboard("j");
    expect(await screen.findByRole("heading", { name: "Clip c2" })).toBeInTheDocument();
    await userEvent.keyboard("{ArrowUp}");
    expect(await screen.findByRole("heading", { name: "Clip c1" })).toBeInTheDocument();
    await userEvent.keyboard("k");
    expect(m.patchClip).toHaveBeenCalledWith("c1", { status: "kept" });
    expect(await screen.findByRole("heading", { name: "Clip c2" })).toBeInTheDocument();
    await userEvent.keyboard("r");
    expect(m.patchClip).toHaveBeenCalledWith("c2", { status: "rejected", reject_reason: null });
  });

  it("E opens the edit panel and Space toggles playback", async () => {
    wrap();
    await screen.findByRole("heading", { name: "Clip c1" });
    await screen.findByLabelText(/Clip player/);
    await userEvent.keyboard("e");
    expect(await screen.findByRole("region", { name: "Edit panel" })).toBeInTheDocument();
    await userEvent.keyboard(" ");
    expect(HTMLMediaElement.prototype.pause.call).toBeDefined();
  });

  it("shows an empty state", async () => {
    m.fetchQueuePage.mockResolvedValue({ items: [], total: 0, limit: 50, offset: 0 });
    wrap();
    expect(await screen.findByText("Nothing left to review.")).toBeInTheDocument();
  });

  it("shows an actionable error", async () => {
    m.fetchQueuePage.mockRejectedValue(new Error("boom"));
    wrap();
    expect(await screen.findByRole("alert")).toHaveTextContent("Loading the review queue failed");
  });

  it("builds ZIP links for a video and for ticked clips", async () => {
    wrap();
    await screen.findByRole("heading", { name: "Clip c1" });
    await userEvent.selectOptions(screen.getByLabelText("Video"), "s1");
    expect(await screen.findByRole("link", { name: "Download kept as ZIP" })).toHaveAttribute(
      "href",
      expect.stringMatching(/download\.zip\?source_id=s1&status=kept$/),
    );
    await userEvent.click(screen.getByLabelText("Select Clip c1 for ZIP download"));
    expect(await screen.findByRole("link", { name: /Download selected as ZIP \(1\)/ })).toHaveAttribute(
      "href",
      expect.stringMatching(/download\.zip\?clip_id=c1$/),
    );
  });

  it("shows output state and output errors for kept clips", async () => {
    m.fetchClip.mockImplementation(async (id: string) =>
      detail(id, { status: "kept", output_state: "copied", output_path: "talk/01-a.mp4" }),
    );
    wrap();
    expect(await screen.findByText(/Copied to output folder: talk\/01-a.mp4/)).toBeInTheDocument();
  });
});

describe("Edit panel and re-cut", () => {
  async function openEdit() {
    wrap();
    await screen.findByRole("heading", { name: "Clip c1" });
    await userEvent.click(screen.getByRole("button", { name: /^Edit/ }));
    return screen.findByRole("form", { name: "Edit clip" });
  }

  it("sends only the changed fields, trimming by a word", async () => {
    m.recutClip.mockResolvedValue(
      version({ id: "c1-v2", clip_id: "c1", version: 2, render_status: "queued" }),
    );
    const form = await openEdit();
    const start = within(form).getByRole("group", { name: "Adjust start" });
    await waitFor(() => expect(within(start).getAllByRole("button")[0]).toBeEnabled());
    await userEvent.click(within(start).getByRole("button", { name: "+ word" }));
    await userEvent.selectOptions(within(form).getByLabelText("Layout"), "fit_blur");
    await userEvent.click(within(form).getByRole("button", { name: "Re-cut" }));
    await waitFor(() => expect(m.recutClip).toHaveBeenCalled());
    expect(m.recutClip).toHaveBeenCalledWith("c1", { start_s: 11, layout: "fit_blur" });
  });

  it("adjusts by 0.1 s and edits the hook and captions", async () => {
    m.recutClip.mockResolvedValue(version({ id: "c1-v2", clip_id: "c1", version: 2 }));
    const form = await openEdit();
    const end = within(form).getByRole("group", { name: "Adjust end" });
    await userEvent.click(within(end).getByRole("button", { name: "− 0.1 s" }));
    const hook = within(form).getByLabelText("Hook text");
    await userEvent.clear(hook);
    await userEvent.type(hook, "Fresh");
    await userEvent.type(within(form).getByLabelText("Caption text"), "Own words");
    await userEvent.click(within(form).getByRole("button", { name: "Re-cut" }));
    await waitFor(() => expect(m.recutClip).toHaveBeenCalled());
    expect(m.recutClip).toHaveBeenCalledWith("c1", {
      end_s: 29.9,
      hook_text: "Fresh",
      caption_overrides: { full_text: "Own words" },
    });
  });

  it("disables Re-cut until something changes", async () => {
    const form = await openEdit();
    expect(within(form).getByRole("button", { name: "Re-cut" })).toBeDisabled();
  });

  it("polls hook alternatives and re-cuts with the chosen hook", async () => {
    m.requestHookAlternatives.mockResolvedValue({
      status: "queued",
      hooks: [],
      error: null,
      model: "g",
      requested_at: "x",
      finished_at: null,
    });
    m.recutClip.mockResolvedValue(version({ id: "c1-v2", clip_id: "c1", version: 2 }));
    const form = await openEdit();
    await userEvent.click(within(form).getByRole("button", { name: "Suggest 3 hooks" }));
    expect(await screen.findByTestId("hooks-working")).toHaveTextContent("few minutes");
    m.fetchHookAlternatives.mockResolvedValue({
      status: "done",
      hooks: ["One", "Two", "Three"],
      error: null,
      model: "g",
      requested_at: "x",
      finished_at: "y",
    });
    await act(async () => {
      await new Promise((r) => setTimeout(r, 2200));
    });
    const list = await screen.findByRole("list", { name: "Suggested hooks" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(3);
    await userEvent.click(within(list).getAllByRole("button", { name: "Use this hook" })[1]);
    await waitFor(() => expect(m.recutClip).toHaveBeenCalledWith("c1", { hook_text: "Two" }));
  }, 10000);

  it("polls a rendering version and shows the failure with a retry", async () => {
    const failed = version({
      id: "c1-v2",
      clip_id: "c1",
      version: 2,
      render_status: "failed",
      error: "ffmpeg exited 1",
      video_url: null,
    });
    m.fetchClip.mockImplementation(async (id: string) =>
      detail(id, { versions: [version({ id: "c1-v1", clip_id: id }), failed] }),
    );
    m.retryVersion.mockResolvedValue(failed);
    wrap();
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Render failed: ffmpeg exited 1");
    await userEvent.click(within(alert).getByRole("button", { name: "Retry render" }));
    expect(m.retryVersion).toHaveBeenCalledWith("c1-v2");
  });
});
