import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
const createUrlSource = vi.fn();
vi.mock("@/lib/api/sources", async (orig) => ({
  ...(await orig<typeof import("@/lib/api/sources")>()),
  createUrlSource: (...args: unknown[]) => createUrlSource(...args),
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn() } }));

vi.mock("next/link", () => ({ default: ({ children }: { children: React.ReactNode }) => <a>{children}</a> }));
vi.mock("@/lib/api/campaigns", async (orig) => ({
  ...(await orig<typeof import("@/lib/api/campaigns")>()),
  fetchCampaigns: async () => [
    {
      id: "c1",
      name: "Summer Push",
      status: "active",
      link: null,
      deadline: null,
      source_count: 0,
      file_count: 0,
      has_watermark: true,
      created_at: "2026-11-10T10:00:00Z",
    },
  ],
}));

import { AddVideoDialog } from "@/components/videos/add-video-dialog";

function setup() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <AddVideoDialog open onOpenChange={() => undefined} />
    </QueryClientProvider>,
  );
}

describe("AddVideoDialog", () => {
  it("keeps submit disabled until the URL and note are valid", async () => {
    setup();
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "From URL" }));
    const submit = screen.getByRole("button", { name: "Add URL" });
    expect(submit).toBeDisabled();

    await user.type(screen.getByLabelText("Video URL"), "ftp://example.com/a.mp4");
    await user.type(screen.getByLabelText("Permission note"), "Campaign X");
    expect(submit).toBeDisabled();
    expect(await screen.findByText(/Only http/)).toBeInTheDocument();

    await user.clear(screen.getByLabelText("Video URL"));
    await user.type(screen.getByLabelText("Video URL"), "https://example.com/a.mp4");
    expect(submit).toBeEnabled();

    await user.clear(screen.getByLabelText("Permission note"));
    expect(submit).toBeDisabled();
    expect(screen.getByText("Permission note is required.")).toBeInTheDocument();
  });

  it("offers the human permission labels and note helper text", () => {
    setup();
    expect(screen.getByRole("option", { name: "My own content" })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "Campaign or creator permission" })).toBeInTheDocument();
    expect(screen.getByText("e.g. campaign name or link")).toBeInTheDocument();
    expect(screen.getByText("0/500")).toBeInTheDocument();
  });

  it("defaults the spoken language to English and sends the chosen one (FR-TRN-06)", async () => {
    createUrlSource.mockResolvedValue({ id: "s1" });
    setup();
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "From URL" }));
    const language = screen.getByLabelText("Spoken language");
    expect(language).toHaveValue("en");
    expect(screen.getByRole("option", { name: "English" })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "Arabic" })).toBeInTheDocument();

    await user.type(screen.getByLabelText("Video URL"), "https://example.com/a.mp4");
    await user.type(screen.getByLabelText("Permission note"), "Campaign X");
    await user.selectOptions(language, "ar");
    await user.click(screen.getByRole("button", { name: "Add URL" }));
    expect(createUrlSource).toHaveBeenCalledWith({
      url: "https://example.com/a.mp4",
      permission_type: "own_content",
      permission_note: "Campaign X",
      language: "ar",
    });
  });

  it("makes the note optional when a campaign is picked and defaults it to the campaign name", async () => {
    createUrlSource.mockResolvedValue({ id: "s9" });
    setup();
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "From URL" }));
    await user.type(screen.getByLabelText("Video URL"), "https://example.com/a.mp4");
    expect(screen.getByRole("button", { name: "Add URL" })).toBeDisabled();

    await screen.findByRole("option", { name: "Summer Push" });
    await user.selectOptions(screen.getByLabelText("Campaign (optional)"), "Summer Push");
    expect(screen.getByLabelText("Permission note (optional)")).toHaveAttribute("placeholder", "Summer Push");
    const submit = screen.getByRole("button", { name: "Add URL" });
    expect(submit).toBeEnabled();
    await user.click(submit);
    expect(createUrlSource).toHaveBeenCalledWith(
      expect.objectContaining({
        campaign_id: "c1",
        watermark_mode: "campaign",
        permission_note: "Summer Push",
      }),
    );
  });
});
