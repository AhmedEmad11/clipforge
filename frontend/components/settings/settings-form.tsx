"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import * as React from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Input, Select } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { describeApiError } from "@/lib/api/errors";
import {
  patchSettings,
  resetSettings,
  SettingsValidationError,
  settingsKeys,
  type SettingItem,
  type SettingsView,
} from "@/lib/api/settings";
import {
  collectChanges,
  formatDefault,
  GROUPS,
  isNumeric,
  stepFor,
  toDraft,
  type Draft,
} from "@/lib/settings";

function initialDrafts(view: SettingsView): Record<string, Draft> {
  return Object.fromEntries(view.settings.map((s) => [s.key, toDraft(s)]));
}

function styleLabel(id: string): string {
  return id.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());
}

interface ControlProps {
  item: SettingItem;
  draft: Draft;
  onChange: (value: Draft) => void;
  describedBy: string;
  invalid: boolean;
}

function Control({ item, draft, onChange, describedBy, invalid }: ControlProps) {
  const id = `setting-${item.key}`;
  const common = { id, "aria-describedby": describedBy, "aria-invalid": invalid || undefined };
  if (item.kind === "bool") {
    return (
      <input
        {...common}
        type="checkbox"
        className="focus-visible:ring-ring size-4 focus-visible:ring-2 focus-visible:outline-none"
        checked={Boolean(draft)}
        onChange={(e) => onChange(e.target.checked)}
      />
    );
  }
  if (item.kind === "choice") {
    return (
      <Select {...common} value={String(draft)} onChange={(e) => onChange(e.target.value)}>
        {item.choices.map((c) => (
          <option key={c} value={c}>
            {c}
          </option>
        ))}
      </Select>
    );
  }
  if (isNumeric(item.kind)) {
    return (
      <Input
        {...common}
        type="number"
        inputMode="decimal"
        min={item.minimum ?? undefined}
        max={item.maximum ?? undefined}
        step={stepFor(item)}
        value={String(draft)}
        onChange={(e) => onChange(e.target.value)}
      />
    );
  }
  return (
    <Input
      {...common}
      type={item.kind === "url" ? "url" : "text"}
      value={String(draft ?? "")}
      onChange={(e) => onChange(e.target.value)}
    />
  );
}

interface FieldProps {
  item: SettingItem;
  draft: Draft;
  error?: string;
  busy: boolean;
  onChange: (value: Draft) => void;
  onReset: () => void;
}

function Field({ item, draft, error, busy, onChange, onReset }: FieldProps) {
  const id = `setting-${item.key}`;
  const helpId = `${id}-help`;
  const errId = `${id}-error`;
  const describedBy = error ? `${helpId} ${errId}` : helpId;
  const isBool = item.kind === "bool";
  const isStyles = item.kind === "styles";

  const meta = (
    <div id={helpId} className="text-muted-foreground space-y-0.5 text-xs">
      <p>{item.help}</p>
      {item.note && <p>{item.note}</p>}
      {item.minimum != null && item.maximum != null && isNumeric(item.kind) && (
        <p>
          Range {item.minimum} to {item.maximum}.
        </p>
      )}
      <p>Default: {formatDefault(item)}</p>
    </div>
  );

  const header = (
    <div className="flex flex-wrap items-center gap-2">
      {isStyles ? (
        <span className="text-sm leading-none font-medium">{item.label}</span>
      ) : (
        <Label htmlFor={id}>{item.label}</Label>
      )}
      {item.overridden && <Badge variant="secondary">Overridden</Badge>}
      {item.overridden && (
        <Button
          type="button"
          variant="ghost"
          size="sm"
          disabled={busy}
          onClick={onReset}
          aria-label={`Reset ${item.label} to default`}
        >
          Reset to default
        </Button>
      )}
    </div>
  );

  const errorLine = error && (
    <p id={errId} className="text-destructive text-sm">
      {error}
    </p>
  );

  if (isStyles) {
    const selected = draft as string[];
    return (
      <fieldset aria-describedby={describedBy} className="space-y-2" data-testid={`field-${item.key}`}>
        <legend className="sr-only">{item.label}</legend>
        {header}
        <div className="flex flex-wrap gap-4">
          {item.choices.map((c) => (
            <label key={c} className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                className="focus-visible:ring-ring size-4 focus-visible:ring-2 focus-visible:outline-none"
                checked={selected.includes(c)}
                onChange={(e) =>
                  onChange(e.target.checked ? [...selected, c] : selected.filter((s) => s !== c))
                }
              />
              {styleLabel(c)}
            </label>
          ))}
        </div>
        {meta}
        {errorLine}
      </fieldset>
    );
  }

  return (
    <div className="space-y-1.5" data-testid={`field-${item.key}`}>
      {isBool ? (
        <div className="flex items-center gap-2">
          <Control
            item={item}
            draft={draft}
            onChange={onChange}
            describedBy={describedBy}
            invalid={!!error}
          />
          {header}
        </div>
      ) : (
        <>
          {header}
          <Control
            item={item}
            draft={draft}
            onChange={onChange}
            describedBy={describedBy}
            invalid={!!error}
          />
        </>
      )}
      {meta}
      {errorLine}
    </div>
  );
}

export function SettingsForm({ view }: { view: SettingsView }) {
  const qc = useQueryClient();
  const [drafts, setDrafts] = React.useState<Record<string, Draft>>(() => initialDrafts(view));
  const [fieldErrors, setFieldErrors] = React.useState<Record<string, string>>({});
  const [status, setStatus] = React.useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const [confirmAll, setConfirmAll] = React.useState(false);

  // Server data is the source of truth after every save or reset.
  React.useEffect(() => {
    setDrafts(initialDrafts(view));
  }, [view]);

  const applyView = (next: SettingsView) => {
    qc.setQueryData(settingsKeys.all, next);
  };

  const save = useMutation({
    mutationFn: (values: Record<string, unknown>) => patchSettings(values),
    onSuccess: (next, values) => {
      applyView(next);
      setFieldErrors({});
      const n = Object.keys(values).length;
      setStatus({
        kind: "ok",
        text: `Saved ${n} ${n === 1 ? "setting" : "settings"}. New values apply to jobs that start from now on.`,
      });
    },
    onError: (err) => {
      if (err instanceof SettingsValidationError) {
        setFieldErrors(err.errors);
        const n = Object.keys(err.errors).length;
        setStatus({
          kind: "error",
          text: `Nothing was saved. ${err.message} Fix the ${n} highlighted ${n === 1 ? "field" : "fields"} and save again.`,
        });
      } else {
        setStatus({
          kind: "error",
          text: `${describeApiError("Saving settings", err)} Your edits are still in the form; try again.`,
        });
      }
    },
  });

  const reset = useMutation({
    mutationFn: (key?: string) => resetSettings(key),
    onSuccess: (next, key) => {
      applyView(next);
      setFieldErrors({});
      setConfirmAll(false);
      setStatus({
        kind: "ok",
        text: key ? "Setting reset to its default." : "All settings reset to their defaults.",
      });
    },
    onError: (err) => {
      setConfirmAll(false);
      setStatus({
        kind: "error",
        text: `${describeApiError("Resetting settings", err)} Nothing was changed; try again.`,
      });
    },
  });

  const changes = React.useMemo(() => collectChanges(view.settings, drafts), [view.settings, drafts]);
  const changedCount = Object.keys(changes.values).length;
  const busy = save.isPending || reset.isPending;
  const anyOverridden = view.settings.some((s) => s.overridden);

  const onSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (Object.keys(changes.errors).length > 0) {
      setFieldErrors(changes.errors);
      setStatus({ kind: "error", text: "Nothing was saved. Fix the highlighted fields and save again." });
      return;
    }
    if (changedCount === 0) return;
    setFieldErrors({});
    setStatus(null);
    save.mutate(changes.values);
  };

  const setDraft = (key: string, value: Draft) => {
    setDrafts((d) => ({ ...d, [key]: value }));
    setFieldErrors((errs) => {
      if (!(key in errs)) return errs;
      const { [key]: _removed, ...rest } = errs;
      void _removed;
      return rest;
    });
  };

  return (
    <form onSubmit={onSubmit} noValidate className="space-y-6" aria-label="Settings">
      {view.warnings.length > 0 && (
        <div
          role="status"
          className="rounded-md border border-amber-500/60 bg-amber-500/10 p-4 text-sm"
          data-testid="settings-warnings"
        >
          <p className="font-medium">Heads up</p>
          <ul className="mt-1 list-disc space-y-1 pl-5">
            {view.warnings.map((w) => (
              <li key={w}>{w}</li>
            ))}
          </ul>
        </div>
      )}

      <p className="text-muted-foreground text-sm">
        Changes apply to jobs that start after you save. Jobs already running keep the values they started
        with.
      </p>

      {GROUPS.map((group) => {
        const items = view.settings.filter((s) => s.group === group.id);
        if (items.length === 0) return null;
        return (
          <fieldset key={group.id} className="bg-card space-y-5 rounded-lg border p-5">
            <legend className="px-2 text-base font-semibold">{group.title}</legend>
            <p className="text-muted-foreground -mt-2 text-sm">{group.blurb}</p>
            {group.id === "scoring" && (
              <p className="text-muted-foreground text-sm">
                The three score weights are normalized, so only their proportions matter (0.7 / 0.15 / 0.15 is
                the same as 70 / 15 / 15).
              </p>
            )}
            {items.map((item) => (
              <Field
                key={item.key}
                item={item}
                draft={drafts[item.key]}
                error={fieldErrors[item.key]}
                busy={busy}
                onChange={(v) => setDraft(item.key, v)}
                onReset={() => reset.mutate(item.key)}
              />
            ))}
          </fieldset>
        );
      })}

      <div className="bg-background sticky bottom-0 flex flex-wrap items-center gap-3 border-t py-3">
        <Button
          type="submit"
          disabled={busy || (changedCount === 0 && Object.keys(changes.errors).length === 0)}
        >
          {save.isPending ? "Saving..." : changedCount > 0 ? `Save ${changedCount} changed` : "Save"}
        </Button>
        <Button
          type="button"
          variant="outline"
          disabled={busy || !anyOverridden}
          onClick={() => setConfirmAll(true)}
        >
          Reset all
        </Button>
        <div
          role="status"
          aria-live="polite"
          data-testid="settings-status"
          className={status?.kind === "error" ? "text-destructive text-sm" : "text-sm"}
        >
          {status?.text}
        </div>
      </div>

      <Dialog
        open={confirmAll}
        onOpenChange={setConfirmAll}
        title="Reset all settings?"
        description="Every setting returns to its default from the environment. Your saved overrides are removed."
      >
        <div className="flex justify-end gap-2">
          <Button type="button" variant="outline" onClick={() => setConfirmAll(false)}>
            Cancel
          </Button>
          <Button
            type="button"
            variant="destructive"
            disabled={reset.isPending}
            onClick={() => reset.mutate(undefined)}
          >
            {reset.isPending ? "Resetting..." : "Reset all settings"}
          </Button>
        </div>
      </Dialog>
    </form>
  );
}
