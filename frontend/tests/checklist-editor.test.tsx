import { render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({ requestChecklistDraft: vi.fn(), fetchChecklistDraft: vi.fn() }));
vi.mock("@/lib/api/campaigns", async (orig) => ({
  ...(await orig<typeof import("@/lib/api/campaigns")>()),
  requestChecklistDraft: (...a: unknown[]) => api.requestChecklistDraft(...a),
  fetchChecklistDraft: (...a: unknown[]) => api.fetchChecklistDraft(...a),
}));

import { ChecklistEditor } from "@/components/campaigns/checklist-editor";

const empty = { watermark_required: false, captions_required: false };

function setup(checklist = empty as never) {
  const onSave = vi.fn();
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ChecklistEditor
        campaignId="c1"
        checklist={checklist}
        onSave={onSave}
        saving={false}
        saveError={null}
        pollMs={1}
      />
    </QueryClientProvider>,
  );
  return { onSave, user: userEvent.setup() };
}

beforeEach(() => vi.clearAllMocks());

describe("ChecklistEditor", () => {
  it("saves edited fields as a checklist", async () => {
    const { onSave, user } = setup();
    const save = screen.getByRole("button", { name: "Save checklist" });
    expect(save).toBeDisabled();
    await user.type(screen.getByLabelText("Minimum length (seconds)"), "20");
    await user.type(screen.getByLabelText("Maximum length (seconds)"), "45");
    await user.click(screen.getByLabelText("Watermark required"));
    await user.type(screen.getByLabelText(/Banned words/), "casino{Enter}bet");
    await user.click(screen.getByRole("button", { name: "Add manual check" }));
    await user.type(screen.getByLabelText("Manual check 1 label"), "No third-party logos");
    await user.click(screen.getByRole("button", { name: "Save checklist" }));
    expect(onSave).toHaveBeenCalledWith({
      min_s: 20,
      max_s: 45,
      watermark_required: true,
      captions_required: false,
      banned_phrases: ["casino", "bet"],
      manual_checks: [{ id: "check-1", label: "No third-party logos" }],
    });
  });

  it("blocks saving when the minimum is above the maximum", async () => {
    const { user } = setup();
    await user.type(screen.getByLabelText("Minimum length (seconds)"), "50");
    await user.type(screen.getByLabelText("Maximum length (seconds)"), "30");
    expect(screen.getByText(/must not be smaller/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save checklist" })).toBeDisabled();
  });

  it("polls the Gemma draft, fills the editor and does not save it", async () => {
    api.requestChecklistDraft.mockResolvedValue("job1");
    let release: (v: unknown) => void = () => undefined;
    const gate = new Promise((r) => (release = r));
    api.fetchChecklistDraft
      .mockResolvedValueOnce({ job_id: "job1", status: "running" })
      .mockImplementationOnce(async () => {
        await gate;
        return {
          job_id: "job1",
          status: "done",
          model: "gemma4:12b",
          draft: {
            min_s: 15,
            max_s: 90,
            watermark_required: true,
            captions_required: true,
            banned_phrases: ["gambling"],
            manual_checks: [{ id: "tag", label: "Tag the brand" }],
          },
        };
      });
    const { onSave, user } = setup();
    await user.click(screen.getByRole("button", { name: "Draft with Gemma" }));
    expect(await screen.findByRole("status")).toHaveTextContent(/several minutes/);
    release(null);
    expect(await screen.findByText(/not saved/)).toBeInTheDocument();
    expect(screen.getByLabelText("Minimum length (seconds)")).toHaveValue("15");
    expect(screen.getByLabelText("Manual check 1 label")).toHaveValue("Tag the brand");
    expect(onSave).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "Save checklist" }));
    expect(onSave).toHaveBeenCalledTimes(1);
  });

  it("explains a failed draft and keeps the editor unchanged", async () => {
    api.requestChecklistDraft.mockResolvedValue("job1");
    api.fetchChecklistDraft.mockResolvedValue({ job_id: "job1", status: "failed", error: "Ollama is down" });
    const { user } = setup();
    await user.click(screen.getByRole("button", { name: "Draft with Gemma" }));
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent(/Ollama is down/));
    expect(screen.getByRole("alert")).toHaveTextContent(/try again/);
    expect(screen.getByLabelText("Minimum length (seconds)")).toHaveValue("");
  });
});
