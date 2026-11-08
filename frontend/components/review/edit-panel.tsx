"use client";

import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";

import { HookAlternatives } from "@/components/review/hook-alternatives";
import { Button } from "@/components/ui/button";
import { Input, Select, Textarea } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  clipKeys,
  fetchClipContext,
  fetchRenderOptions,
  type ClipVersion,
  type RecutRequest,
} from "@/lib/api/clips";
import { describeApiError } from "@/lib/api/errors";
import {
  buildRecutRequest,
  formFromVersion,
  isEmptyRequest,
  validateRecut,
  type RecutForm,
} from "@/lib/recut";
import { markInClip, stepEndByWord, stepSeconds, stepStartByWord } from "@/lib/trim";

interface Props {
  clipId: string;
  /** Latest version: what the re-cut starts from. */
  base: ClipVersion;
  recutting: boolean;
  error: string | null;
  onRecut: (req: RecutRequest) => void;
}

function Stepper({
  label,
  value,
  onWord,
  onSec,
  wordsReady,
}: {
  label: string;
  value: number;
  onWord: (dir: -1 | 1) => void;
  onSec: (delta: number) => void;
  wordsReady: boolean;
}) {
  return (
    <div className="space-y-1">
      <div className="flex items-baseline gap-2">
        <span className="text-sm font-medium">{label}</span>
        <span className="font-mono text-sm tabular-nums" data-testid={`${label.toLowerCase()}-value`}>
          {value.toFixed(3)} s
        </span>
      </div>
      <div className="flex flex-wrap gap-1" role="group" aria-label={`Adjust ${label.toLowerCase()}`}>
        <Button size="sm" variant="outline" disabled={!wordsReady} onClick={() => onWord(-1)}>
          − word
        </Button>
        <Button size="sm" variant="outline" disabled={!wordsReady} onClick={() => onWord(1)}>
          + word
        </Button>
        <Button size="sm" variant="outline" onClick={() => onSec(-0.1)}>
          − 0.1 s
        </Button>
        <Button size="sm" variant="outline" onClick={() => onSec(0.1)}>
          + 0.1 s
        </Button>
      </div>
    </div>
  );
}

export function EditPanel({ clipId, base, recutting, error, onRecut }: Props) {
  const [form, setForm] = useState<RecutForm>(() => formFromVersion(base));
  const set = <K extends keyof RecutForm>(k: K, v: RecutForm[K]) => setForm((f) => ({ ...f, [k]: v }));

  const options = useQuery({
    queryKey: clipKeys.options(),
    queryFn: fetchRenderOptions,
    staleTime: Infinity,
  });
  const context = useQuery({
    queryKey: clipKeys.context(clipId, base.id),
    queryFn: () => fetchClipContext(clipId, base.id),
    staleTime: 60_000,
  });
  const words = useMemo(() => context.data?.words ?? [], [context.data]);
  const marked = useMemo(() => markInClip(words, form.startS, form.endS), [words, form.startS, form.endS]);
  const maxEnd = context.data?.source_duration_s ?? Number.MAX_SAFE_INTEGER;

  const req = buildRecutRequest(base, form);
  const invalid = validateRecut(form, options.data?.clip_min_s ? Math.min(1, options.data.clip_min_s) : 1);
  const unchanged = isEmptyRequest(req);
  const duration = form.endS - form.startS;

  const submit = (override?: Partial<RecutForm>) => {
    const f = { ...form, ...override };
    const r = buildRecutRequest(base, f);
    if (validateRecut(f) || isEmptyRequest(r)) return;
    onRecut(r);
  };

  return (
    <form
      aria-label="Edit clip"
      className="space-y-4"
      onSubmit={(e) => {
        e.preventDefault();
        submit();
      }}
    >
      <p className="text-muted-foreground text-xs">
        Editing from version {base.version}. Re-cut renders a new version; older versions are kept.
      </p>

      <div className="grid gap-3 sm:grid-cols-2">
        <Stepper
          label="Start"
          value={form.startS}
          wordsReady={words.length > 0}
          onWord={(d) => set("startS", Math.min(stepStartByWord(words, form.startS, d), form.endS - 0.1))}
          onSec={(d) => set("startS", stepSeconds(form.startS, d, 0, form.endS - 0.1))}
        />
        <Stepper
          label="End"
          value={form.endS}
          wordsReady={words.length > 0}
          onWord={(d) => set("endS", Math.max(stepEndByWord(words, form.endS, d), form.startS + 0.1))}
          onSec={(d) => set("endS", stepSeconds(form.endS, d, form.startS + 0.1, maxEnd))}
        />
      </div>
      <p className="text-muted-foreground text-xs">Length {duration.toFixed(1)} s</p>

      {context.isError && (
        <p role="alert" className="text-destructive text-sm">
          {describeApiError("Loading the words around the clip", context.error)} Word steps are unavailable;
          the 0.1 s buttons still work.
        </p>
      )}
      {marked.length > 0 && (
        <p
          className="max-h-32 overflow-y-auto rounded-md border p-2 text-sm leading-relaxed"
          aria-label="Transcript around the clip"
        >
          {marked.map((w) => (
            <span key={w.idx} data-in-clip={w.in_clip} className={w.in_clip ? "" : "text-muted-foreground"}>
              {w.text}{" "}
            </span>
          ))}
        </p>
      )}

      <div className="space-y-1">
        <Label htmlFor="edit-hook">Hook text</Label>
        <Textarea
          id="edit-hook"
          rows={2}
          maxLength={400}
          value={form.hookText}
          onChange={(e) => set("hookText", e.target.value)}
        />
        <p className="text-muted-foreground text-xs">Shown at the start of the clip. Empty removes it.</p>
      </div>

      <div className="space-y-1">
        <Label htmlFor="edit-captions">Caption text</Label>
        <Textarea
          id="edit-captions"
          rows={3}
          value={form.captionText}
          placeholder="Empty uses the transcript words."
          onChange={(e) => set("captionText", e.target.value)}
        />
      </div>

      <div className="grid gap-3 sm:grid-cols-2">
        <div className="space-y-1">
          <Label htmlFor="edit-layout">Layout</Label>
          <Select
            id="edit-layout"
            value={form.layout}
            onChange={(e) => set("layout", e.target.value as RecutForm["layout"])}
          >
            {(options.data?.layouts ?? [{ id: base.layout, label: base.layout, description: "" }]).map(
              (l) => (
                <option key={l.id} value={l.id}>
                  {l.label}
                </option>
              ),
            )}
          </Select>
        </div>
        <div className="space-y-1">
          <Label htmlFor="edit-style">Caption style</Label>
          <Select
            id="edit-style"
            value={form.captionStyle}
            onChange={(e) => set("captionStyle", e.target.value)}
          >
            {(options.data?.caption_styles ?? [{ id: base.caption_style, label: base.caption_style }]).map(
              (s) => (
                <option key={s.id} value={s.id}>
                  {s.label}
                </option>
              ),
            )}
          </Select>
        </div>
        <div className="space-y-1">
          <Label htmlFor="edit-thumb">Thumbnail time (s into the clip)</Label>
          <Input
            id="edit-thumb"
            type="number"
            min={0}
            step={0.1}
            value={form.thumbnailTimeS ?? ""}
            onChange={(e) => set("thumbnailTimeS", e.target.value === "" ? null : Number(e.target.value))}
          />
        </div>
      </div>

      <div aria-live="polite">
        {invalid && !unchanged && <p className="text-destructive text-sm">{invalid}</p>}
        {error && (
          <p role="alert" className="text-destructive text-sm">
            {error}
          </p>
        )}
      </div>

      <div className="flex flex-wrap gap-2">
        <Button type="submit" disabled={recutting || unchanged || !!invalid}>
          {recutting ? "Starting..." : "Re-cut"}
        </Button>
        <Button
          type="button"
          variant="outline"
          disabled={unchanged}
          onClick={() => setForm(formFromVersion(base))}
        >
          Reset
        </Button>
      </div>

      <HookAlternatives
        clipId={clipId}
        busy={recutting}
        onUse={(hook) => {
          set("hookText", hook);
          submit({ hookText: hook });
        }}
      />
    </form>
  );
}
