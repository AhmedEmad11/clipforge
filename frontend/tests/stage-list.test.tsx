import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { StageList } from "@/components/source/stage-list";
import type { StageRun } from "@/lib/api/sources";

const base: StageRun = {
  stage: "probe",
  status: "queued",
  attempts: 0,
  max_attempts: 3,
  progress: null,
  started_at: null,
  finished_at: null,
  error: null,
  output_ref: null,
};

describe("StageList", () => {
  it("shows the error and a Retry button for a failed stage", async () => {
    const onRetry = vi.fn();
    render(
      <StageList
        stages={[
          { ...base, stage: "download", status: "done", attempts: 1, progress: 1 },
          {
            ...base,
            stage: "probe",
            status: "failed",
            attempts: 3,
            error: "Probe failed: unreadable file. Upload it again.",
          },
        ]}
        onRetry={onRetry}
      />,
    );
    const probe = screen.getByTestId("stage-probe");
    expect(within(probe).getByText("Failed")).toBeInTheDocument();
    expect(within(probe).getByRole("alert")).toHaveTextContent(
      "Probe failed: unreadable file. Upload it again.",
    );
    expect(within(probe).getByText("3 of 3")).toBeInTheDocument();
    await userEvent.click(within(probe).getByRole("button", { name: "Retry stage Probe" }));
    expect(onRetry).toHaveBeenCalledWith("probe");
    expect(within(screen.getByTestId("stage-download")).queryByRole("button")).toBeNull();
  });

  it("shows a progress bar for running stages", () => {
    render(
      <StageList
        stages={[{ ...base, stage: "download", status: "running", progress: 0.42, attempts: 1 }]}
        onRetry={vi.fn()}
      />,
    );
    expect(screen.getByRole("progressbar", { name: "Download progress" })).toHaveAttribute(
      "aria-valuenow",
      "42",
    );
  });
});
