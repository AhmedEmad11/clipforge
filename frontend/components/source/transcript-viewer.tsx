"use client";

import { useQuery } from "@tanstack/react-query";
import { memo, useCallback, useEffect, useMemo, useRef, useState } from "react";

import { ManualClipBar } from "@/components/source/manual-clip-bar";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { isRtl, LANGUAGE_LABELS, type SourceLanguage } from "@/lib/language";
import { describeApiError } from "@/lib/api/errors";
import { fetchTranscript, sourceKeys, type StageRun, type Transcript } from "@/lib/api/sources";
import {
  findActiveWord,
  findMatches,
  formatTimestamp,
  LOW_CONFIDENCE,
  prepareTranscript,
  type PreparedTranscript,
} from "@/lib/transcript";

type VideoRef = React.RefObject<HTMLVideoElement | null>;

const WORD_CLASS =
  "cursor-pointer rounded-sm px-px hover:bg-accent focus-visible:ring-ring focus-visible:ring-2 focus-visible:outline-none " +
  "data-[low=true]:underline data-[low=true]:decoration-dotted data-[low=true]:decoration-muted-foreground " +
  "data-[match=true]:bg-yellow-200 data-[match=true]:text-black data-[current=true]:ring-2 data-[current=true]:ring-yellow-600 " +
  "data-[candidate=true]:bg-sky-200 data-[candidate=true]:text-black data-[sel=true]:bg-emerald-300 data-[sel=true]:text-black data-[active=true]:bg-primary data-[active=true]:text-primary-foreground";

/**
 * Words are plain buttons with no per-word handlers or hooks. Clicks are handled by one
 * delegated listener on the container, and the active/match state is toggled directly on
 * the DOM nodes (data attributes), so playback never re-renders the ~10k words of a long
 * video. The memo keeps React from touching segments after the first render.
 */
const Segment = memo(function Segment({
  transcript,
  segIndex,
}: {
  transcript: PreparedTranscript;
  segIndex: number;
}) {
  const seg = transcript.segments[segIndex];
  const nodes = [];
  for (let i = seg.first; i < seg.first + seg.count; i++) {
    const w = transcript.words[i];
    const low = w.prob != null && w.prob < LOW_CONFIDENCE;
    nodes.push(
      <button
        key={i}
        type="button"
        tabIndex={-1}
        data-w={i}
        data-low={low ? "true" : undefined}
        title={low ? `Low confidence (${Math.round((w.prob ?? 0) * 100)}%)` : undefined}
        className={WORD_CLASS}
      >
        {w.text}
      </button>,
      " ",
    );
  }
  return (
    <p
      data-seg={segIndex}
      className="data-[active=true]:bg-muted grid grid-cols-[3.5rem_1fr] items-baseline gap-2 rounded-md px-2 py-1 text-sm leading-relaxed"
    >
      <button
        type="button"
        dir="ltr"
        data-ts={seg.first}
        aria-label={`Play from ${formatTimestamp(seg.start)}`}
        className="text-muted-foreground focus-visible:ring-ring rounded-sm text-right font-mono text-xs tabular-nums hover:underline focus-visible:ring-2 focus-visible:outline-none"
      >
        {formatTimestamp(seg.start)}
      </button>
      <span dir="auto">{nodes}</span>
    </p>
  );
});

function setAttr(el: HTMLElement | undefined, name: string, on: boolean) {
  if (!el) return;
  if (on) el.setAttribute(name, "true");
  else el.removeAttribute(name);
}

export interface HighlightRange {
  start: number;
  end: number;
}

interface Selection {
  anchor: number;
  start: number;
  end: number;
  /** The first word is chosen; the last one is still to be picked. */
  pending: boolean;
}

export function TranscriptView({
  transcript,
  videoRef,
  highlight = null,
  sourceId,
}: {
  transcript: Transcript;
  videoRef: VideoRef;
  highlight?: HighlightRange | null;
  /** Enables "Create clip from selection" (FR-REV-07). */
  sourceId?: string;
}) {
  const prepared = useMemo(() => prepareTranscript(transcript), [transcript]);
  const containerRef = useRef<HTMLDivElement>(null);
  const wordEls = useRef<HTMLElement[]>([]);
  const segEls = useRef<HTMLElement[]>([]);
  const activeWord = useRef(-1);
  const [follow, setFollow] = useState(true);
  // Manual scrolling pauses auto-scroll until the user clicks a word or "Resume".
  const [paused, setPaused] = useState(false);
  const followRef = useRef(true);
  useEffect(() => {
    followRef.current = follow && !paused;
  }, [follow, paused]);

  const [selectMode, setSelectMode] = useState(false);
  const [selection, setSelection] = useState<Selection | null>(null);

  const [query, setQuery] = useState("");
  const [current, setCurrent] = useState(0);
  const matches = useMemo(() => findMatches(prepared.norm, query), [prepared, query]);
  const matchCount = matches.length;
  const currentIdx = matchCount ? Math.min(current, matchCount - 1) : 0;

  useEffect(() => {
    const root = containerRef.current;
    if (!root) return;
    wordEls.current = [];
    root.querySelectorAll<HTMLElement>("[data-w]").forEach((el) => {
      wordEls.current[Number(el.dataset.w)] = el;
    });
    segEls.current = [];
    root.querySelectorAll<HTMLElement>("[data-seg]").forEach((el) => {
      segEls.current[Number(el.dataset.seg)] = el;
    });
    activeWord.current = -1;
  }, [prepared]);

  const syncActive = useCallback(() => {
    const video = videoRef.current;
    if (!video) return;
    const next = findActiveWord(prepared.starts, prepared.ends, video.currentTime);
    const prev = activeWord.current;
    if (next === prev) return;
    activeWord.current = next;
    const prevSeg = prev >= 0 ? prepared.words[prev].seg : -1;
    const nextSeg = next >= 0 ? prepared.words[next].seg : -1;
    if (prev >= 0) setAttr(wordEls.current[prev], "data-active", false);
    if (next >= 0) setAttr(wordEls.current[next], "data-active", true);
    if (prevSeg !== nextSeg) {
      if (prevSeg >= 0) setAttr(segEls.current[prevSeg], "data-active", false);
      if (nextSeg >= 0) {
        const el = segEls.current[nextSeg];
        setAttr(el, "data-active", true);
        if (followRef.current) el?.scrollIntoView?.({ block: "nearest" });
      }
    }
  }, [prepared, videoRef]);

  // Follow playback: `timeupdate`/`seeked` for correctness, rAF while playing for smoothness.
  useEffect(() => {
    const video = videoRef.current;
    if (!video) return;
    let raf = 0;
    const tick = () => {
      syncActive();
      raf = requestAnimationFrame(tick);
    };
    const start = () => {
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(tick);
    };
    const stop = () => {
      cancelAnimationFrame(raf);
      syncActive();
    };
    video.addEventListener("play", start);
    video.addEventListener("pause", stop);
    video.addEventListener("ended", stop);
    video.addEventListener("timeupdate", syncActive);
    video.addEventListener("seeked", syncActive);
    if (!video.paused) start();
    syncActive();
    return () => {
      cancelAnimationFrame(raf);
      video.removeEventListener("play", start);
      video.removeEventListener("pause", stop);
      video.removeEventListener("ended", stop);
      video.removeEventListener("timeupdate", syncActive);
      video.removeEventListener("seeked", syncActive);
    };
  }, [syncActive, videoRef]);

  // Search highlights are toggled on the DOM nodes, like the active word.
  useEffect(() => {
    const marked: HTMLElement[] = [];
    for (const m of matches) {
      for (let i = m.start; i < m.start + m.length; i++) {
        const el = wordEls.current[i];
        if (el) {
          el.setAttribute("data-match", "true");
          marked.push(el);
        }
      }
    }
    return () => marked.forEach((el) => el.removeAttribute("data-match"));
  }, [matches, prepared]);

  useEffect(() => {
    const m = matches[currentIdx];
    if (!m) return;
    const els = wordEls.current.slice(m.start, m.start + m.length);
    els.forEach((el) => el?.setAttribute("data-current", "true"));
    return () => els.forEach((el) => el?.removeAttribute("data-current"));
  }, [matches, currentIdx, prepared]);

  // The words of the candidate being played are marked like search matches (data attribute).
  useEffect(() => {
    if (!highlight) return;
    const marked: HTMLElement[] = [];
    for (let i = 0; i < prepared.words.length; i++) {
      if (prepared.starts[i] >= highlight.start - 0.01 && prepared.ends[i] <= highlight.end + 0.01) {
        const el = wordEls.current[i];
        if (el) {
          el.setAttribute("data-candidate", "true");
          marked.push(el);
        }
      }
    }
    return () => marked.forEach((el) => el.removeAttribute("data-candidate"));
  }, [highlight, prepared]);

  // The selected word range for a manual clip is marked like the other highlights.
  useEffect(() => {
    if (!selection) return;
    const marked: HTMLElement[] = [];
    for (let i = selection.start; i <= selection.end; i++) {
      const el = wordEls.current[i];
      if (el) {
        el.setAttribute("data-sel", "true");
        marked.push(el);
      }
    }
    return () => marked.forEach((el) => el.removeAttribute("data-sel"));
  }, [selection, prepared]);

  const pickWord = (index: number, extend: boolean) => {
    setSelection((cur) => {
      if (cur && (cur.pending || extend)) {
        return {
          anchor: cur.anchor,
          start: Math.min(cur.anchor, index),
          end: Math.max(cur.anchor, index),
          pending: false,
        };
      }
      return { anchor: index, start: index, end: index, pending: true };
    });
  };

  const seek = useCallback(
    (time: number, play: boolean) => {
      const video = videoRef.current;
      if (!video) return;
      video.currentTime = time;
      if (play) {
        const p = video.play() as Promise<void> | undefined;
        p?.catch?.(() => undefined);
      }
      syncActive();
    },
    [syncActive, videoRef],
  );

  const onClick = (e: React.MouseEvent<HTMLDivElement>) => {
    const target = (e.target as HTMLElement).closest<HTMLElement>("[data-w], [data-ts]");
    if (!target) return;
    const index = Number(target.dataset.w ?? target.dataset.ts);
    const word = prepared.words[index];
    if (!word) return;
    const isWord = target.dataset.w != null;
    if (sourceId && isWord && (selectMode || e.shiftKey)) {
      pickWord(index, e.shiftKey);
      return;
    }
    setPaused(false);
    seek(word.start, true);
  };

  // Words are not in the tab order (10k tab stops would be unusable). Tab reaches one
  // timestamp button per segment; arrow keys move between words, Enter/Space activates.
  // In a right-to-left transcript the arrows follow the screen, so Left moves to the next word.
  const rtl = isRtl(transcript.language);
  const onKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    const t = e.target as HTMLElement;
    if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
    const forward = e.key === (rtl ? "ArrowLeft" : "ArrowRight");
    let index: number | null = null;
    if (t.dataset.w != null) index = Number(t.dataset.w) + (forward ? 1 : -1);
    else if (t.dataset.ts != null && forward) index = Number(t.dataset.ts);
    if (index == null) return;
    const el = wordEls.current[index];
    if (el) {
      e.preventDefault();
      el.focus();
      el.scrollIntoView?.({ block: "nearest" });
    }
  };

  const goTo = (delta: number) => {
    if (matchCount === 0) return;
    const next = (currentIdx + delta + matchCount) % matchCount;
    setCurrent(next);
    const m = matches[next];
    seek(prepared.words[m.start].start, false);
    wordEls.current[m.start]?.scrollIntoView?.({ block: "center" });
  };

  if (prepared.words.length === 0) {
    return (
      <p className="text-muted-foreground text-sm">
        No speech was detected in this video, so there is no transcript. Check that the video has an audio
        track.
      </p>
    );
  }

  return (
    <div className="space-y-3">
      <p className="text-muted-foreground text-xs">
        Language: {LANGUAGE_LABELS[transcript.language as SourceLanguage] ?? transcript.language} · Model:{" "}
        {transcript.model ?? "unknown"}
      </p>
      <div className="flex flex-wrap items-center gap-2">
        <Input
          type="search"
          aria-label="Search transcript"
          placeholder="Search transcript"
          className="max-w-56"
          value={query}
          onChange={(e) => {
            setQuery(e.target.value);
            setCurrent(0);
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              goTo(e.shiftKey ? -1 : 1);
            }
          }}
        />
        {query.trim() && (
          <>
            <span className="text-muted-foreground text-xs" aria-live="polite" data-testid="match-count">
              {matchCount === 0 ? "No matches" : `${currentIdx + 1} of ${matchCount}`}
            </span>
            <Button size="sm" variant="outline" disabled={matchCount === 0} onClick={() => goTo(-1)}>
              Previous
            </Button>
            <Button size="sm" variant="outline" disabled={matchCount === 0} onClick={() => goTo(1)}>
              Next
            </Button>
          </>
        )}
        <label className="ml-auto flex items-center gap-1.5 text-xs">
          <input
            type="checkbox"
            checked={follow}
            onChange={(e) => {
              setFollow(e.target.checked);
              setPaused(false);
            }}
          />
          Follow along
        </label>
        {sourceId && (
          <Button
            size="sm"
            variant={selectMode ? "default" : "outline"}
            aria-pressed={selectMode}
            onClick={() => {
              setSelectMode((m) => !m);
              if (selectMode) setSelection(null);
            }}
          >
            Select range for a clip
          </Button>
        )}
        {follow && paused && (
          <Button size="sm" variant="ghost" onClick={() => setPaused(false)}>
            Resume following
          </Button>
        )}
      </div>
      {sourceId && selectMode && !selection && (
        <p className="text-muted-foreground text-xs">
          Click the first word, then the last word of the moment. Shift+click extends a selection.
        </p>
      )}
      {sourceId && selection && (
        <ManualClipBar
          sourceId={sourceId}
          startS={prepared.words[selection.start].start}
          endS={prepared.words[selection.end].end}
          pending={selection.pending}
          onPreview={() => seek(prepared.words[selection.start].start, true)}
          onClear={() => setSelection(null)}
          onCreated={() => {
            setSelection(null);
            setSelectMode(false);
          }}
        />
      )}
      <div
        ref={containerRef}
        role="region"
        aria-label="Transcript"
        dir={rtl ? "rtl" : "ltr"}
        lang={transcript.language}
        className="max-h-[60vh] space-y-1 overflow-y-auto rounded-md border p-2"
        onClick={onClick}
        onKeyDown={onKeyDown}
        onWheel={() => setPaused(true)}
        onTouchMove={() => setPaused(true)}
      >
        {prepared.segments.map((_, i) => (
          <Segment key={i} transcript={prepared} segIndex={i} />
        ))}
      </div>
    </div>
  );
}

export function TranscriptPanel({
  sourceId,
  stage,
  videoRef,
  highlight = null,
}: {
  sourceId: string;
  stage: StageRun | undefined;
  videoRef: VideoRef;
  highlight?: HighlightRange | null;
}) {
  const done = stage?.status === "done";
  const query = useQuery({
    queryKey: sourceKeys.transcript(sourceId, stage?.finished_at ?? null),
    queryFn: () => fetchTranscript(sourceId),
    enabled: done,
    staleTime: Infinity,
  });

  let body: React.ReactNode;
  if (stage?.status === "failed") {
    body = (
      <p className="text-muted-foreground text-sm">
        The Transcribe stage failed. See the Pipeline section below for the error and a Retry button.
      </p>
    );
  } else if (!done) {
    body = (
      <p className="text-muted-foreground text-sm">
        Transcript will appear when the Transcribe stage finishes.
      </p>
    );
  } else if (query.isPending) {
    body = <p className="text-muted-foreground text-sm">Loading transcript...</p>;
  } else if (query.isError) {
    body = (
      <div className="space-y-2">
        <p role="alert" className="text-destructive text-sm">
          {describeApiError("Loading the transcript", query.error)}
        </p>
        <Button size="sm" variant="outline" onClick={() => query.refetch()}>
          Try again
        </Button>
      </div>
    );
  } else {
    body = (
      <TranscriptView transcript={query.data} videoRef={videoRef} highlight={highlight} sourceId={sourceId} />
    );
  }

  return (
    <section aria-label="Transcript section" className="space-y-2">
      <h2 className="text-lg font-semibold">Transcript</h2>
      {body}
    </section>
  );
}
