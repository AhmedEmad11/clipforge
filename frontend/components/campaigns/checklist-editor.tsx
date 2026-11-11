"use client";

import { useMutation } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { Input, Textarea } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  fetchChecklistDraft,
  requestChecklistDraft,
  type Checklist,
  type ChecklistDraft,
} from "@/lib/api/campaigns";
import { describeApiError } from "@/lib/api/errors";
import {
  checklistToForm,
  formToChecklist,
  newCheckId,
  validateChecklistForm,
  type ChecklistForm,
} from "@/lib/campaigns";

const MAX_WAIT_MS = 20 * 60_000;

/**
 * Editable rules checklist (FR-CMP-03). "Draft with Gemma" fills the editor but never saves:
 * the owner reviews it and presses Save checklist.
 */
export function ChecklistEditor({
  campaignId,
  checklist,
  onSave,
  saving,
  saveError,
  pollMs = 2000,
}: {
  campaignId: string;
  checklist: Checklist;
  onSave: (c: Checklist) => void;
  saving: boolean;
  saveError: string | null;
  pollMs?: number;
}) {
  const [form, setForm] = useState<ChecklistForm>(() => checklistToForm(checklist));
  const [dirty, setDirty] = useState(false);
  const [draftModel, setDraftModel] = useState<string | null>(null);
  const [fromDraft, setFromDraft] = useState(false);
  const [draftStatus, setDraftStatus] = useState<string | null>(null);
  const [draftError, setDraftError] = useState<string | null>(null);
  const cancelled = useRef(false);
  useEffect(() => {
    cancelled.current = false;
    return () => {
      cancelled.current = true;
    };
  }, []);

  const errors = validateChecklistForm(form);
  const invalid = Object.keys(errors).length > 0;
  const edit = (patch: Partial<ChecklistForm>) => {
    setForm((f) => ({ ...f, ...patch }));
    setDirty(true);
  };

  const draft = useMutation({
    mutationFn: async (): Promise<ChecklistDraft> => {
      setDraftStatus("queued");
      const jobId = await requestChecklistDraft(campaignId);
      const started = Date.now();
      for (;;) {
        const d = await fetchChecklistDraft(campaignId, jobId);
        if (cancelled.current) throw new Error("cancelled");
        setDraftStatus(d.status);
        if (d.status === "done" || d.status === "failed") return d;
        if (Date.now() - started > MAX_WAIT_MS) {
          throw new Error(
            "Gemma did not answer in 20 minutes. Check that Ollama is running, then try again.",
          );
        }
        await new Promise((r) => setTimeout(r, pollMs));
      }
    },
    onSuccess: (d) => {
      setDraftStatus(null);
      if (d.status === "done" && d.draft) {
        setForm(checklistToForm(d.draft));
        setDraftModel(d.model ?? null);
        setFromDraft(true);
        setDirty(true);
        setDraftError(null);
      } else {
        setDraftError(
          `Drafting the checklist failed: ${d.error ?? "Gemma returned no usable draft."} Check that Ollama is running (System page), then try again, or fill the checklist by hand.`,
        );
      }
    },
    onError: (err) => {
      setDraftStatus(null);
      if (!cancelled.current) setDraftError(describeApiError("Drafting the checklist", err));
    },
  });

  return (
    <section aria-label="Rules checklist" className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <Button
          type="button"
          variant="outline"
          disabled={draft.isPending}
          onClick={() => {
            setDraftError(null);
            draft.mutate();
          }}
        >
          {draft.isPending ? "Drafting..." : "Draft with Gemma"}
        </Button>
        <p className="text-muted-foreground text-xs">
          Reads the rules text and the TXT and MD files. Nothing is saved until you press Save checklist.
        </p>
      </div>
      {draft.isPending && (
        <p role="status" className="text-sm">
          Gemma is drafting the checklist ({draftStatus === "running" ? "running" : "waiting in the queue"}
          ). A cold model load can take several minutes. You can keep editing; the draft replaces the fields
          below when it arrives.
        </p>
      )}
      {draftError && (
        <p role="alert" className="text-destructive text-sm">
          {draftError}
        </p>
      )}
      {fromDraft && (
        <p role="note" className="rounded-md border border-amber-500/60 bg-amber-500/10 px-3 py-2 text-sm">
          <strong>Draft from {draftModel ?? "Gemma"}, not saved.</strong> Check every field against the
          campaign rules, change what is wrong, then press Save checklist.
        </p>
      )}

      <div className="grid gap-3 sm:grid-cols-2">
        <div className="space-y-1">
          <Label htmlFor="cl-min">Minimum length (seconds)</Label>
          <Input
            id="cl-min"
            inputMode="decimal"
            value={form.minS}
            aria-invalid={!!errors.minS}
            onChange={(e) => edit({ minS: e.target.value })}
          />
          {errors.minS && (
            <p role="alert" className="text-destructive text-sm">
              {errors.minS}
            </p>
          )}
        </div>
        <div className="space-y-1">
          <Label htmlFor="cl-max">Maximum length (seconds)</Label>
          <Input
            id="cl-max"
            inputMode="decimal"
            value={form.maxS}
            aria-invalid={!!errors.maxS}
            onChange={(e) => edit({ maxS: e.target.value })}
          />
          {errors.maxS && (
            <p role="alert" className="text-destructive text-sm">
              {errors.maxS}
            </p>
          )}
        </div>
      </div>

      <div className="flex flex-wrap gap-x-6 gap-y-2">
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={form.watermarkRequired}
            onChange={(e) => edit({ watermarkRequired: e.target.checked })}
          />
          Watermark required
        </label>
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={form.captionsRequired}
            onChange={(e) => edit({ captionsRequired: e.target.checked })}
          />
          Captions required
        </label>
      </div>

      <div className="space-y-1">
        <Label htmlFor="cl-banned">Banned words or phrases (one per line)</Label>
        <Textarea
          id="cl-banned"
          rows={4}
          value={form.phrasesText}
          onChange={(e) => edit({ phrasesText: e.target.value })}
        />
        <p className="text-muted-foreground text-xs">
          Checked against the spoken words, the captions and the headline of every clip.
        </p>
      </div>

      <fieldset className="space-y-2">
        <legend className="text-sm font-medium">Manual checks</legend>
        <p className="text-muted-foreground text-xs">
          Things only you can verify. You tick them per clip in Review before Keep.
        </p>
        <ul className="space-y-2">
          {form.checks.map((c, i) => (
            <li key={c.id} className="flex gap-2">
              <Input
                aria-label={`Manual check ${i + 1} label`}
                value={c.label}
                maxLength={200}
                onChange={(e) =>
                  edit({
                    checks: form.checks.map((x) => (x.id === c.id ? { ...x, label: e.target.value } : x)),
                  })
                }
              />
              <Button
                type="button"
                variant="ghost"
                size="sm"
                aria-label={`Remove manual check ${i + 1}`}
                onClick={() => edit({ checks: form.checks.filter((x) => x.id !== c.id) })}
              >
                Remove
              </Button>
            </li>
          ))}
        </ul>
        {errors.checks && (
          <p role="alert" className="text-destructive text-sm">
            {errors.checks}
          </p>
        )}
        <Button
          type="button"
          variant="outline"
          size="sm"
          onClick={() => edit({ checks: [...form.checks, { id: newCheckId(form.checks), label: "" }] })}
        >
          Add manual check
        </Button>
      </fieldset>

      {saveError && (
        <p role="alert" className="text-destructive text-sm">
          {saveError}
        </p>
      )}
      <div className="flex items-center gap-3">
        <Button
          type="button"
          disabled={saving || invalid || (!dirty && !fromDraft)}
          onClick={() => {
            onSave(formToChecklist(form));
          }}
        >
          {saving ? "Saving..." : "Save checklist"}
        </Button>
        {dirty && !saving && <span className="text-muted-foreground text-xs">Unsaved changes</span>}
      </div>
    </section>
  );
}
