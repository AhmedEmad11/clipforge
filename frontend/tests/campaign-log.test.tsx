import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("next/link", () => ({ default: ({ children }: { children: React.ReactNode }) => <a>{children}</a> }));

const m = vi.hoisted(() => ({ fetchLog: vi.fn(), patchClip: vi.fn() }));
vi.mock("@/lib/api/clips", async (orig) => {
  const real = await orig<typeof import("@/lib/api/clips")>();
  return {
    ...real,
    ...Object.fromEntries(Object.entries(m).map(([k, f]) => [k, (...a: unknown[]) => f(...a)])),
  };
});
vi.mock("@/lib/api/sources", async (orig) => ({
  ...(await orig<typeof import("@/lib/api/sources")>()),
  fetchSources: async () => [],
}));
vi.mock("@/lib/api/campaigns", async (orig) => ({
  ...(await orig<typeof import("@/lib/api/campaigns")>()),
  fetchCampaigns: async () => [{ id: "camp1", name: "Summer Push", status: "active" }],
}));

import { LogView } from "@/components/log/log-view";
import { rulesStatus } from "@/components/log/rules-badge";
import { KeepBlockedError } from "@/lib/api/clips";
import { logClip, logSource } from "./fixtures-clips";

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
        campaign_id: "camp1",
        campaign_name: "Summer Push",
        clips: [
          logClip("pass", { rules_passed: true }),
          logClip("over", { status: "kept", rules_passed: false, rules_override_reason: "Owner approved" }),
          logClip("fail", { rules_passed: false }),
          logClip("none"),
        ],
      }),
    ],
    total: 1,
    limit: 20,
    offset: 0,
  });
});

describe("Log with campaigns", () => {
  it("derives the rules status", () => {
    expect(rulesStatus({ rules_passed: null })).toBeNull();
    expect(rulesStatus({ rules_passed: true })).toBe("passed");
    expect(rulesStatus({ rules_passed: false })).toBe("failed");
    expect(rulesStatus({ rules_passed: false, rules_override_reason: "ok" })).toBe("overridden");
  });

  it("shows the campaign and the rules status of each clip", async () => {
    wrap();
    expect(await screen.findByText("Campaign: Summer Push")).toBeInTheDocument();
    expect(within(await screen.findByTestId("log-clip-pass")).getByText("Rules passed")).toBeInTheDocument();
    const over = screen.getByTestId("log-clip-over");
    expect(within(over).getByText("Rules overridden")).toHaveAttribute(
      "title",
      "Kept with override: Owner approved",
    );
    expect(within(over).getByText(/Override reason:/).parentElement).toHaveTextContent("Owner approved");
    expect(within(screen.getByTestId("log-clip-fail")).getByText("Rules failed")).toBeInTheDocument();
    expect(within(screen.getByTestId("log-clip-none")).queryByText(/^Rules/)).toBeNull();
  });

  it("filters by campaign", async () => {
    wrap();
    await screen.findByTestId("log-clip-pass");
    await screen.findByRole("option", { name: "Summer Push" });
    await userEvent.selectOptions(screen.getByLabelText("Campaign"), "Summer Push");
    await waitFor(() => expect(m.fetchLog).toHaveBeenLastCalledWith(null, null, 0, 20, "camp1"));
  });

  it("explains a blocked Keep from the status select", async () => {
    m.patchClip.mockRejectedValue(
      new KeepBlockedError("Campaign rules not met.", [
        { rule: "length", label: "Length", ok: false, reason: "52 s is over the maximum." },
      ]),
    );
    wrap();
    const row = await screen.findByTestId("log-clip-fail");
    await userEvent.selectOptions(within(row).getByLabelText("Status"), "kept");
    expect(await within(row).findByRole("alert")).toHaveTextContent(/Open the clip in Review/);
  });
});
