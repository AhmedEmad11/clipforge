import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { SettingsForm } from "@/components/settings/settings-form";
import type { SettingItem, SettingsView } from "@/lib/api/settings";

const patch = vi.fn();
const reset = vi.fn();

vi.mock("@/lib/api/settings", async (orig) => {
  const real = await orig<typeof import("@/lib/api/settings")>();
  return { ...real, patchSettings: (v: unknown) => patch(v), resetSettings: (k?: string) => reset(k) };
});

import { SettingsValidationError } from "@/lib/api/settings";

const base = { choices: [], minimum: null, maximum: null, note: null, overridden: false };
function item(over: Partial<SettingItem> & Pick<SettingItem, "key" | "group" | "kind">): SettingItem {
  return { ...base, label: over.key, help: `${over.key} help`, value: null, default: null, ...over };
}

function makeView(overrides: Partial<SettingsView> = {}): SettingsView {
  return {
    settings: [
      item({
        key: "ollama_url",
        group: "llm",
        kind: "url",
        label: "Ollama URL",
        value: "http://a:1",
        default: "http://a:1",
      }),
      item({
        key: "ollama_model",
        group: "llm",
        kind: "str",
        label: "Ollama model",
        value: "gemma4:12b",
        default: "gemma4:12b",
        overridden: true,
      }),
      item({
        key: "whisper_device",
        group: "transcription",
        kind: "choice",
        label: "Whisper device",
        choices: ["auto", "cuda", "cpu"],
        value: "auto",
        default: "auto",
      }),
      item({
        key: "highlight_top_n",
        group: "highlights",
        kind: "int",
        label: "Candidates per video",
        minimum: 1,
        maximum: 50,
        value: 15,
        default: 15,
      }),
      item({
        key: "highlight_weight_llm",
        group: "scoring",
        kind: "float",
        label: "LLM weight",
        minimum: 0,
        maximum: 100,
        value: 0.7,
        default: 0.7,
      }),
      item({
        key: "caption_styles_enabled",
        group: "rendering",
        kind: "styles",
        label: "Caption styles",
        choices: ["bold_yellow", "clean_white"],
        value: ["bold_yellow", "clean_white"],
        default: ["bold_yellow", "clean_white"],
      }),
      item({
        key: "auto_render",
        group: "rendering",
        kind: "bool",
        label: "Auto render",
        value: true,
        default: true,
      }),
    ],
    models_cached: { whisper_dir: "/m", whisper: [] },
    warnings: ["Whisper model 'small' is not downloaded yet (about 1.6 GB) and needs internet."],
    ...overrides,
  } as SettingsView;
}

function setup(view = makeView()) {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <SettingsForm view={view} />
    </QueryClientProvider>,
  );
}

describe("SettingsForm", () => {
  beforeEach(() => {
    patch.mockReset();
    reset.mockReset();
  });

  it("renders a control per kind, groups, warnings and overridden marker", () => {
    setup();
    expect(screen.getByRole("group", { name: "LLM" })).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "Scoring" })).toBeInTheDocument();
    expect(screen.getByLabelText("Ollama URL")).toHaveAttribute("type", "url");
    expect(screen.getByLabelText("Ollama model")).toHaveAttribute("type", "text");
    expect(screen.getByLabelText("Whisper device").tagName).toBe("SELECT");
    expect(screen.getByLabelText("Candidates per video")).toHaveAttribute("type", "number");
    expect(screen.getByLabelText("Auto render")).toHaveAttribute("type", "checkbox");
    expect(screen.getByLabelText("Bold yellow")).toBeChecked();
    expect(screen.getByTestId("settings-warnings")).toHaveTextContent("needs internet");
    expect(screen.getByText(/normalized/)).toBeInTheDocument();
    expect(screen.getAllByText("Overridden")).toHaveLength(1);
    expect(screen.getByRole("button", { name: /Save/ })).toBeDisabled();
  });

  it("sends only changed keys", async () => {
    const user = userEvent.setup();
    patch.mockResolvedValue(makeView());
    setup();
    await user.clear(screen.getByLabelText("Candidates per video"));
    await user.type(screen.getByLabelText("Candidates per video"), "20");
    await user.selectOptions(screen.getByLabelText("Whisper device"), "cpu");
    await user.click(screen.getByLabelText("Auto render"));
    await user.click(screen.getByRole("button", { name: /Save 3 changed/ }));
    await waitFor(() => expect(patch).toHaveBeenCalledTimes(1));
    expect(patch).toHaveBeenCalledWith({ highlight_top_n: 20, whisper_device: "cpu", auto_render: false });
    expect(await screen.findByText(/Saved 3 settings/)).toBeInTheDocument();
  });

  it("shows field-level 422 errors and a summary", async () => {
    const user = userEvent.setup();
    patch.mockRejectedValue(
      new SettingsValidationError("Some settings are invalid.", { highlight_top_n: "Must be at most 50." }),
    );
    setup();
    await user.clear(screen.getByLabelText("Candidates per video"));
    await user.type(screen.getByLabelText("Candidates per video"), "99");
    await user.click(screen.getByRole("button", { name: /Save/ }));
    const field = await screen.findByTestId("field-highlight_top_n");
    expect(within(field).getByText("Must be at most 50.")).toBeInTheDocument();
    expect(screen.getByLabelText("Candidates per video")).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByTestId("settings-status")).toHaveTextContent(/Nothing was saved/);
  });

  it("blocks disabling every caption style locally", async () => {
    const user = userEvent.setup();
    setup();
    await user.click(screen.getByLabelText("Bold yellow"));
    await user.click(screen.getByLabelText("Clean white"));
    await user.click(screen.getByRole("button", { name: /Save/ }));
    expect(patch).not.toHaveBeenCalled();
    expect(screen.getByText("Keep at least one caption style enabled.")).toBeInTheDocument();
  });

  it("resets a single key and all keys after confirmation", async () => {
    const user = userEvent.setup();
    reset.mockResolvedValue(makeView());
    setup();
    await user.click(screen.getByRole("button", { name: "Reset Ollama model to default" }));
    await waitFor(() => expect(reset).toHaveBeenCalledWith("ollama_model"));

    await user.click(screen.getByRole("button", { name: "Reset all" }));
    expect(reset).toHaveBeenCalledTimes(1);
    await user.click(await screen.findByRole("button", { name: "Reset all settings" }));
    await waitFor(() => expect(reset).toHaveBeenLastCalledWith(undefined));
  });
});
