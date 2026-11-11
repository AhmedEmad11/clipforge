import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

vi.mock("next/link", () => ({ default: ({ children }: { children: React.ReactNode }) => <a>{children}</a> }));
const summary = (id: string, name: string, status: "active" | "ended") => ({
  id,
  name,
  status,
  link: null,
  deadline: null,
  source_count: 0,
  file_count: 0,
  has_watermark: false,
  created_at: "2026-11-10T10:00:00Z",
});
vi.mock("@/lib/api/campaigns", async (orig) => ({
  ...(await orig<typeof import("@/lib/api/campaigns")>()),
  fetchCampaigns: async () => [
    summary("b", "Beta", "active"),
    summary("a", "Alpha", "active"),
    summary("z", "Old one", "ended"),
  ],
}));

import { CampaignPicker, pickerOptions } from "@/components/campaigns/campaign-picker";

describe("CampaignPicker", () => {
  it("lists active campaigns by name and reports the choice", async () => {
    const onChange = vi.fn();
    render(
      <QueryClientProvider client={new QueryClient()}>
        <CampaignPicker value={null} onChange={onChange} />
      </QueryClientProvider>,
    );
    const select = await screen.findByLabelText("Campaign (optional)");
    await screen.findByRole("option", { name: "Alpha" });
    expect(screen.getAllByRole("option").map((o) => o.textContent)).toEqual(["No campaign", "Alpha", "Beta"]);
    await userEvent.setup().selectOptions(select, "Beta");
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ id: "b", name: "Beta" }));
  });

  it("keeps the current campaign even when it has ended", () => {
    const all = [summary("a", "Alpha", "active"), summary("z", "Old one", "ended")];
    expect(pickerOptions(all, "z").map((c) => c.id)).toEqual(["a", "z"]);
    expect(pickerOptions(all, null).map((c) => c.id)).toEqual(["a"]);
  });
});
