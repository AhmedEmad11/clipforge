import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("next/link", () => ({ default: ({ children }: { children: React.ReactNode }) => <a>{children}</a> }));

const m = vi.hoisted(() => ({
  fetchQueuePage: vi.fn(),
  fetchClip: vi.fn(),
  patchClip: vi.fn(),
  setManualChecks: vi.fn(),
  recheckVersion: vi.fn(),
  fetchClipContext: vi.fn(),
  fetchRenderOptions: vi.fn(),
  fetchHookAlternatives: vi.fn(),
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
vi.mock("@/lib/api/campaigns", async (orig) => ({
  ...(await orig<typeof import("@/lib/api/campaigns")>()),
  fetchCampaigns: async () => [{ id: "camp1", name: "Summer Push", status: "active" }],
  fetchCampaign: async () => ({
    id: "camp1",
    name: "Summer Push",
    link: null,
    rules_text: "No profanity. Keep it under 45 seconds.",
    files: [{ id: "f1", filename: "brief.pdf", download_url: "/api/campaigns/camp1/files/f1/download" }],
  }),
}));

import { OverrideDialog, validateOverrideReason } from "@/components/review/override-dialog";
import { ReviewView } from "@/components/review/review-view";
import { KeepBlockedError, type RuleResult } from "@/lib/api/clips";
import { detail, queueClip, version } from "./fixtures-clips";

const failedLength: RuleResult = {
  rule: "length",
  label: "Length",
  ok: false,
  reason: "52.0 s is over the 45 s maximum.",
};
const okWatermark: RuleResult = { rule: "watermark", label: "Watermark", ok: true, reason: "" };
const manualRule: RuleResult = {
  rule: "manual:check-1",
  label: "No third-party logos",
  ok: false,
  reason: "Not ticked.",
};

function campaignClip(id: string, results: RuleResult[]) {
  const v = version({
    id: `${id}-v1`,
    clip_id: id,
    rule_results: { passed: results.every((r) => r.ok), evaluated_at: "2026-11-11T10:00:00Z", results },
    manual_checks: {},
  });
  return detail(id, {
    campaign_id: "camp1",
    campaign_name: "Summer Push",
    current_version: v,
    versions: [v],
  });
}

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
  m.fetchQueuePage.mockResolvedValue({
    items: ["c1", "c2"].map((id) => queueClip(id, { campaign_id: "camp1", campaign_name: "Summer Push" })),
    total: 2,
    limit: 50,
    offset: 0,
  });
  m.fetchClip.mockImplementation(async (id: string) =>
    campaignClip(id, [failedLength, okWatermark, manualRule]),
  );
  m.fetchRenderOptions.mockResolvedValue({
    layouts: [],
    caption_styles: [],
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
    words: [],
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

describe("OverrideDialog", () => {
  it("lists the failed rules and requires a non-blank reason", async () => {
    const onSubmit = vi.fn();
    render(
      <OverrideDialog
        open
        clipTitle="Clip c1"
        failed={[failedLength]}
        pending={false}
        error={null}
        onCancel={vi.fn()}
        onSubmit={onSubmit}
      />,
    );
    expect(screen.getByRole("list", { name: "Failed rules" })).toHaveTextContent("over the 45 s maximum");
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Keep anyway" }));
    expect(onSubmit).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent(/Write why/);
    await user.type(screen.getByLabelText("Reason (required)"), "   ");
    await user.click(screen.getByRole("button", { name: "Keep anyway" }));
    expect(onSubmit).not.toHaveBeenCalled();
    await user.clear(screen.getByLabelText("Reason (required)"));
    await user.type(screen.getByLabelText("Reason (required)"), "Owner approved the longer cut");
    await user.click(screen.getByRole("button", { name: "Keep anyway" }));
    expect(onSubmit).toHaveBeenCalledWith("Owner approved the longer cut");
  });

  it("validates the reason length", () => {
    expect(validateOverrideReason("")).toMatch(/Write why/);
    expect(validateOverrideReason("x".repeat(501))).toMatch(/at most 500/);
    expect(validateOverrideReason("ok")).toBeNull();
  });
});

describe("Review with a campaign", () => {
  it("shows the campaign badge, the rules panel with check results and the stored rules", async () => {
    wrap();
    await screen.findByRole("heading", { name: "Clip c1" });
    expect(screen.getAllByText(/Summer Push/).length).toBeGreaterThan(1);
    const toggle = screen.getByRole("button", { name: /Campaign rules: Summer Push/ });
    expect(toggle).toHaveAttribute("aria-expanded", "true"); // a failing version opens the panel
    const results = await screen.findByRole("list", { name: "Check results" });
    expect(within(results).getByTestId("rule-length")).toHaveTextContent("Fail");
    expect(within(results).getByTestId("rule-length")).toHaveTextContent("over the 45 s maximum");
    expect(within(results).getByTestId("rule-watermark")).toHaveTextContent("Pass");
    expect(await screen.findByText(/No profanity/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "brief.pdf" })).toHaveAttribute(
      "href",
      expect.stringContaining("inline=true"),
    );
  });

  it("ticks a manual check and re-checks", async () => {
    m.setManualChecks.mockResolvedValue(version());
    m.recheckVersion.mockResolvedValue(version());
    wrap();
    const user = userEvent.setup();
    await screen.findByRole("list", { name: "Check results" });
    await user.click(screen.getByLabelText("No third-party logos"));
    expect(m.setManualChecks).toHaveBeenCalledWith("c1-v1", { "check-1": true });
    await user.click(screen.getByRole("button", { name: "Re-check" }));
    expect(m.recheckVersion).toHaveBeenCalledWith("c1-v1");
  });

  it("opens the override dialog on a blocked Keep (K) and resends with the reason", async () => {
    m.patchClip.mockImplementation(async (id: string, body: { override_reason?: string }) => {
      if (!body.override_reason)
        throw new KeepBlockedError("Campaign rules not met.", [failedLength, manualRule]);
      return {
        ...campaignClip(id, [failedLength]),
        status: "kept",
        current_version: {
          ...campaignClip(id, []).current_version!,
          rules_override_reason: body.override_reason,
        },
      };
    });
    wrap();
    const user = userEvent.setup();
    await screen.findByRole("heading", { name: "Clip c1" });
    (document.activeElement as HTMLElement).blur();
    await user.keyboard("k");

    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByRole("list", { name: "Failed rules" })).toHaveTextContent(
      "No third-party logos",
    );
    expect(m.patchClip).toHaveBeenCalledWith("c1", { status: "kept" });

    // Typing in the dialog must not fire shortcuts (K = keep, R = reject).
    await user.type(within(dialog).getByLabelText("Reason (required)"), "kr approved by owner");
    expect(m.patchClip).toHaveBeenCalledTimes(1);

    await user.click(within(dialog).getByRole("button", { name: "Keep anyway" }));
    await waitFor(() =>
      expect(m.patchClip).toHaveBeenLastCalledWith("c1", {
        status: "kept",
        override_reason: "kr approved by owner",
      }),
    );
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(await screen.findByRole("heading", { name: "Clip c2" })).toBeInTheDocument();
  });

  it("filters the queue by campaign", async () => {
    wrap();
    await screen.findByRole("list", { name: "Review queue" });
    await screen.findByRole("option", { name: "Summer Push" });
    await userEvent.selectOptions(screen.getByLabelText("Campaign"), "Summer Push");
    await waitFor(() =>
      expect(m.fetchQueuePage).toHaveBeenLastCalledWith(expect.objectContaining({ campaignId: "camp1" }), 0),
    );
  });
});
