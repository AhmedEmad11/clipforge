import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const importInboxFile = vi.fn();
let failNext = false;
vi.mock("@/lib/api/inbox", async (orig) => ({
  ...(await orig<typeof import("@/lib/api/inbox")>()),
  importInboxFile: async (...args: unknown[]) => {
    if (failNext) throw new ApiError("That file is no longer in the inbox", 404);
    return importInboxFile(...args);
  },
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn() } }));

import { InboxItems } from "@/components/videos/inbox-card";
import { originLabel } from "@/components/videos/video-list";
import { ApiError } from "@/lib/api/errors";
import type { InboxItem } from "@/lib/api/inbox";

const base = { size_bytes: 2048, modified_at: "2026-11-07T10:00:00Z", reason: null };
const items: InboxItem[] = [
  { ...base, relative_path: "loose.mp4", status: "needs_permission" },
  { ...base, relative_path: "notes.txt", status: "unsupported", reason: "Unsupported file type '.txt'." },
  { ...base, relative_path: "new.mp4", status: "waiting" },
];

function setup() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <InboxItems data={{ inbox_path_hint: "~/ClipForge/inbox", items }} />
    </QueryClientProvider>,
  );
}

describe("InboxItems", () => {
  beforeEach(() => {
    importInboxFile.mockReset();
    failNext = false;
  });

  it("renders each status", () => {
    setup();
    expect(screen.getByText("~/ClipForge/inbox")).toBeInTheDocument();
    expect(screen.getByText("Needs permission")).toBeInTheDocument();
    expect(screen.getByText(/Not imported: Unsupported file type/)).toBeInTheDocument();
    expect(screen.getByText("Waiting for copy to finish")).toBeInTheDocument();
    // only the needs-permission file has an import form
    expect(screen.getAllByRole("button", { name: "Import" })).toHaveLength(1);
  });

  it("requires a note before importing, then sends the trimmed values", async () => {
    importInboxFile.mockResolvedValue({ id: "s1" });
    setup();
    const user = userEvent.setup();
    const form = within(screen.getByRole("form", { name: "Import loose.mp4" }));

    await user.click(form.getByRole("button", { name: "Import" }));
    expect(form.getByText("Permission note is required.")).toBeInTheDocument();
    expect(importInboxFile).not.toHaveBeenCalled();

    await user.selectOptions(form.getByLabelText("Permission type"), "other");
    await user.type(form.getByLabelText("Permission note"), "  friend said ok ");
    await user.click(form.getByRole("button", { name: "Import" }));
    expect(importInboxFile).toHaveBeenCalledWith({
      relative_path: "loose.mp4",
      permission_type: "other",
      permission_note: "friend said ok",
      language: "en",
    });
  });

  it("sends the chosen spoken language with the import (FR-SRC-10)", async () => {
    importInboxFile.mockResolvedValue({ id: "s1" });
    setup();
    const user = userEvent.setup();
    const form = within(screen.getByRole("form", { name: "Import loose.mp4" }));
    expect(form.getByLabelText("Spoken language")).toHaveValue("en");
    await user.selectOptions(form.getByLabelText("Spoken language"), "ar");
    await user.type(form.getByLabelText("Permission note"), "ok");
    await user.click(form.getByRole("button", { name: "Import" }));
    expect(importInboxFile).toHaveBeenCalledWith(expect.objectContaining({ language: "ar" }));
  });

  it("shows server errors", async () => {
    failNext = true;
    setup();
    const user = userEvent.setup();
    const form = within(screen.getByRole("form", { name: "Import loose.mp4" }));
    await user.type(form.getByLabelText("Permission note"), "ok");
    await user.click(form.getByRole("button", { name: "Import" }));
    expect(await form.findByText(/no longer in the inbox/)).toBeInTheDocument();
  });

  it("labels the inbox origin", () => {
    expect(originLabel("inbox")).toBe("Inbox");
  });
});
