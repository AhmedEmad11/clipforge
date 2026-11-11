import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("next/link", () => ({ default: ({ children }: { children: React.ReactNode }) => <a>{children}</a> }));

const m = vi.hoisted(() => ({
  fetchLog: vi.fn(),
  addPostLink: vi.fn(),
  deletePostLink: vi.fn(),
  patchClip: vi.fn(),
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

import { LogView } from "@/components/log/log-view";
import { logClip, logSource } from "./fixtures-clips";
import { todayIso } from "@/lib/post-link";

function wrap() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <LogView />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  m.fetchLog.mockResolvedValue({
    items: [
      logSource({
        status_counts: { to_review: 1, posted: 1 },
        clips: [
          logClip("c1"),
          logClip("c2", {
            status: "posted",
            post_links: [
              {
                id: "l1",
                clip_id: "c2",
                platform: "tiktok",
                url: "https://tiktok.com/x",
                posted_at: "2026-11-01T00:00:00Z",
                created_at: "2026-11-01T00:00:00Z",
              },
            ],
          }),
        ],
      }),
    ],
    total: 1,
    limit: 20,
    offset: 0,
  });
});

describe("Log", () => {
  it("renders videos, status counts, clips and links", async () => {
    wrap();
    const card = await screen.findByTestId("log-source-s1");
    expect(within(card).getByRole("list", { name: "Clips by status" })).toHaveTextContent("Posted: 1");
    expect(within(card).getByText("Clip c1")).toBeInTheDocument();
    expect(within(card).getByRole("link", { name: "https://tiktok.com/x" })).toBeInTheDocument();
  });

  it("passes the filters to the API", async () => {
    wrap();
    await screen.findByTestId("log-source-s1");
    await userEvent.selectOptions(
      screen.getByRole("search", { name: "Log filters" }).querySelector("#log-status")!,
      "posted",
    );
    await waitFor(() => expect(m.fetchLog).toHaveBeenLastCalledWith(null, "posted", 0, 20, null));
  });

  it("validates the link client-side before calling the API", async () => {
    wrap();
    const row = await screen.findByTestId("log-clip-c1");
    await userEvent.click(within(row).getByRole("button", { name: "Add post link" }));
    expect(within(row).getByLabelText("Posted on")).toHaveValue(todayIso());
    await userEvent.type(within(row).getByLabelText("Link"), "ftp://nope.test");
    await userEvent.click(within(row).getByRole("button", { name: "Add link" }));
    expect(await within(row).findByRole("alert")).toHaveTextContent(/http/);
    expect(m.addPostLink).not.toHaveBeenCalled();
  });

  it("adds a link and tells the owner the clip is posted", async () => {
    m.addPostLink.mockResolvedValue({ id: "l2", clip_status: "posted" });
    wrap();
    const row = await screen.findByTestId("log-clip-c1");
    await userEvent.click(within(row).getByRole("button", { name: "Add post link" }));
    await userEvent.selectOptions(within(row).getByLabelText("Platform"), "youtube_shorts");
    await userEvent.type(within(row).getByLabelText("Link"), "https://youtube.com/shorts/abc");
    await userEvent.click(within(row).getByRole("button", { name: "Add link" }));
    await waitFor(() =>
      expect(m.addPostLink).toHaveBeenCalledWith("c1", {
        platform: "youtube_shorts",
        url: "https://youtube.com/shorts/abc",
        posted_at: todayIso(),
      }),
    );
    const { toast } = await import("sonner");
    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith(expect.stringContaining("marked as posted")),
    );
  });

  it("deletes a link and lets the owner override the status", async () => {
    m.deletePostLink.mockResolvedValue(undefined);
    m.patchClip.mockResolvedValue({});
    wrap();
    const row = await screen.findByTestId("log-clip-c2");
    await userEvent.click(within(row).getByRole("button", { name: "Delete TikTok link" }));
    expect(m.deletePostLink).toHaveBeenCalledWith("l1");
    await userEvent.selectOptions(within(row).getByRole("combobox", { name: "Status" }), "kept");
    expect(m.patchClip).toHaveBeenCalledWith("c2", { status: "kept" });
  });

  it("saves notes after typing stops", async () => {
    m.patchClip.mockResolvedValue({ notes: "great" });
    wrap();
    const row = await screen.findByTestId("log-clip-c1");
    await userEvent.type(within(row).getByLabelText("Notes"), "great");
    await waitFor(() => expect(m.patchClip).toHaveBeenCalledWith("c1", { notes: "great" }), {
      timeout: 2000,
    });
  });

  it("shows an empty state", async () => {
    m.fetchLog.mockResolvedValue({ items: [], total: 0, limit: 20, offset: 0 });
    wrap();
    expect(await screen.findByText("The Log is empty.")).toBeInTheDocument();
  });
});
