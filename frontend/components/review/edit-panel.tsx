"use client";

import { useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";

import { BoundaryStrip } from "@/components/review/boundary-strip";
import { EndPreview } from "@/components/review/end-preview";
import { HookAlternatives } from "@/components/review/hook-alternatives";
import { TimeInput } from "@/components/review/time-input";
import { Badge } from "@/components/ui/badge";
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
import { fetchSettings, settingsKeys } from "@/lib/api/settings";
import {
  formatClock,
  nextSentenceEnd,
  prevSentenceEnd,
  snapEndToTime,
  validateBoundaries,
} from "@/lib/boundary";
import {
  buildRecutRequest,
  formFromVersion,
  isEmptyRequest,
  validateRecut,
  type RecutForm,
} from "@/lib/recut";
import { stepEndByWord, stepSeconds, stepStartByWord } from "@/lib/trim";

interface Props {
  clipId: string;
  /** Latest version: what the re-cut starts from. */
  base: ClipVersion;
  recutting: boolean;
  error: string | null;
  onRecut: (req: RecutRequest) => void;
  sourceId: string;
  /** Version the player shows: its clip-relative time 0 is that version's start_s. */
  playerVersion?: ClipVersion | null;
  videoRef?: React.RefObject<HTMLVideoElement | null>;
  /** Set to true to scroll to and focus the end controls; `onFocusEndHandled` resets it. */
  focusEnd?: boolean;
  onFocusEndHandled?: () => void;
}

function settingNumber(items: { key: string; value: unknown }[] | undefined, key: string): number | null {
  const v = items?.find((i) => i.key === key)?.value;
  return typeof v === "number" ? v : null;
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

export function EditPanel({
  clipId,
  base,
  recutting,
  error,
  onRecut,
  sourceId,
  playerVersion = null,
  videoRef,
  focusEnd = false,
  onFocusEndHandled,
}: Props) {
  const endRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!focusEnd) return;
    const el = endRef.current;
    el?.scrollIntoView?.({ block: "center", behavior: "smooth" });
    el?.focus({ preventScroll: true });
    onFocusEndHandled?.();
  }, [focusEnd, onFocusEndHandled]);

  const [form, setForm] = useState<RecutForm>(() => formFromVersion(base));
  const set = <K extends keyof RecutForm>(k: K, v: RecutForm[K]) => setForm((f) => ({ ...f, [k]: v }));

  const options = useQuery({
    queryKey: clipKeys.options(),
    queryFn: fetchRenderOptions,
    staleTime: Infinity,
  });
  const context = useQuery({
    queryKey: clipKeys.context(clipId, base.id),
    queryFn: () => fetchClipContext(clipId, base.id, 30),
    staleTime: 60_000,
  });
  const settings = useQuery({ queryKey: settingsKeys.all, queryFn: fetchSettings, staleTime: 60_000 });
  const maxClipS = settingNumber(settings.data?.settings, "clip_max_s") ?? options.data?.clip_max_s ?? null;
  const overrunS = settingNumber(settings.data?.settings, "clip_overrun_s") ?? 0;
  const words = useMemo(() => context.data?.words ?? [], [context.data]);
  const sourceDurationS = context.data?.source_duration_s ?? null;
  const maxEnd = sourceDurationS ?? Number.MAX_SAFE_INTEGER;

  const req = buildRecutRequest(base, form);
  const invalid =
    validateRecut(form, options.data?.clip_min_s ? Math.min(1, options.data.clip_min_s) : 1) ??
    validateBoundaries({ start: form.startS, end: form.endS, durationS: sourceDurationS });
  const unchanged = isEmptyRequest(req);
  const duration = form.endS - form.startS;
  const tooLong = maxClipS != null && duration > maxClipS + overrunS + 0.05;
  const nextStop = nextSentenceEnd(words, form.endS);
  const prevStop = prevSentenceEnd(words, form.endS, form.startS + 1);
  const setEnd = (t: number) => set("endS", Math.min(Math.max(t, form.startS + 0.1), maxEnd));
  const checkEnd = (t: number) =>
    validateBoundaries({ start: form.startS, end: t, durationS: sourceDurationS });
  const checkStart = (t: number) =>
    validateBoundaries({ start: t, end: form.endS, durationS: sourceDurationS });
  const endAtPlayhead = () => {
    const video = videoRef?.current;
    if (!video || !playerVersion) return;
    const t = playerVersion.start_s + video.currentTime;
    const snapped = words.length > 0 ? snapEndToTime(words, t) : Math.round(t * 1000) / 1000;
    if (checkEnd(snapped) === null) set("endS", snapped);
  };

  const submit = (override?: Partial<RecutForm>) => {
    const f = { ...form, ...override };
    const r = buildRecutRequest(base, f);
    if (validateRecut(f)) return;
    // An empty request re-renders the same range and settings with the current pipeline
    // (for example improved framing); it still makes a new version (FR-RND-09).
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

      <div
        ref={endRef}
        tabIndex={-1}
        aria-label="End controls"
        className="space-y-3 rounded-md border p-3 outline-none focus-visible:ring-2"
      >
        <div className="flex flex-wrap items-end gap-4">
          <Stepper
            label="End"
            value={form.endS}
            wordsReady={words.length > 0}
            onWord={(d) => set("endS", Math.max(stepEndByWord(words, form.endS, d), form.startS + 0.1))}
            onSec={(d) => set("endS", stepSeconds(form.endS, d, form.startS + 0.1, maxEnd))}
          />
          <TimeInput label="End time" value={form.endS} check={checkEnd} onCommit={(t) => set("endS", t)} />
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={!prevStop}
            onClick={() => prevStop && setEnd(prevStop.end_s)}
          >
            Previous full stop
          </Button>
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={!nextStop}
            onClick={() => nextStop && setEnd(nextStop.end_s)}
          >
            Next full stop
          </Button>
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={!videoRef || !playerVersion}
            onClick={endAtPlayhead}
          >
            End at playhead
          </Button>
          <span className="text-muted-foreground text-xs">Pause where the speaker finishes, then click.</span>
        </div>
        <BoundaryStrip
          kind="end"
          words={words}
          startS={form.startS}
          endS={form.endS}
          before={20}
          after={20}
          onPick={setEnd}
        />
        <p className="text-muted-foreground text-xs">
          Click a word to end the clip right after it. Bold words with a ■ finish a sentence; dimmed words are
          outside the clip.
        </p>
        <EndPreview sourceId={sourceId} startS={form.startS} endS={form.endS} />
        <div className="flex flex-wrap items-center gap-2 text-sm" aria-live="polite">
          <span data-testid="pending-length">Length {duration.toFixed(1)} s</span>
          {tooLong && (
            <Badge variant="outline" className="border-amber-500 text-amber-600">
              Longer than the {Math.round(maxClipS! + overrunS)} s limit (max {Math.round(maxClipS!)} s +{" "}
              {Math.round(overrunS)} s overrun)
            </Badge>
          )}
          <span className="text-muted-foreground text-xs">Ends at {formatClock(form.endS)}</span>
        </div>
      </div>

      <div className="space-y-2 rounded-md border p-3">
        <div className="flex flex-wrap items-end gap-4">
          <Stepper
            label="Start"
            value={form.startS}
            wordsReady={words.length > 0}
            onWord={(d) => set("startS", Math.min(stepStartByWord(words, form.startS, d), form.endS - 0.1))}
            onSec={(d) => set("startS", stepSeconds(form.startS, d, 0, form.endS - 0.1))}
          />
          <TimeInput
            label="Start time"
            value={form.startS}
            check={checkStart}
            onCommit={(t) => set("startS", t)}
          />
        </div>
        <BoundaryStrip
          kind="start"
          words={words}
          startS={form.startS}
          endS={form.endS}
          before={8}
          after={6}
          onPick={(t) => set("startS", Math.min(t, form.endS - 0.1))}
        />
      </div>

      {context.isError && (
        <p role="alert" className="text-destructive text-sm">
          {describeApiError("Loading the words around the clip", context.error)} Word steps are unavailable;
          the 0.1 s buttons and the time fields still work.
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
        <Button
          type="submit"
          disabled={recutting || !!invalid}
          title={unchanged ? "Render this clip again with the same settings" : undefined}
        >
          {recutting ? "Starting..." : unchanged ? "Re-render" : "Re-cut"}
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
