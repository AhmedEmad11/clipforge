"use client";

import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";

import { ClipFocus } from "@/components/review/clip-focus";
import { OverrideDialog } from "@/components/review/override-dialog";
import { QueueFiltersBar } from "@/components/review/filters";
import { QueueList } from "@/components/review/queue-list";
import { useReviewShortcuts } from "@/components/review/use-review-shortcuts";
import { Button, buttonVariants } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import {
  clipKeys,
  clipTitle,
  DEFAULT_FILTERS,
  deleteVersion,
  fetchClip,
  fetchQueuePage,
  isRenderActive,
  KeepBlockedError,
  patchClip,
  type RuleResult,
  recutClip,
  retryVersion,
  zipUrl,
  type ClipDetail,
  type ClipStatus,
  type ClipVersion,
  type QueueClip,
  type QueueFilters,
  type RecutRequest,
} from "@/lib/api/clips";
import { describeApiError } from "@/lib/api/errors";
import { SHORTCUT_HELP, type ReviewAction } from "@/lib/shortcuts";
import { cn } from "@/lib/utils";

export function ShortcutHelp() {
  return (
    <p className="text-muted-foreground text-xs" data-testid="shortcut-help">
      <span className="font-medium">Keys:</span>{" "}
      {SHORTCUT_HELP.map((s, i) => (
        <span key={s.action}>
          {i > 0 && " · "}
          <kbd className="bg-muted rounded px-1">{s.keys}</kbd> {s.label}
        </span>
      ))}
    </p>
  );
}

function Skeleton({ className }: { className?: string }) {
  return <div aria-hidden className={cn("bg-muted animate-pulse rounded-md", className)} />;
}

interface ReviewViewProps {
  initialClipId?: string | null;
  initialSourceId?: string | null;
}

export function ReviewView({ initialClipId = null, initialSourceId = null }: ReviewViewProps) {
  const queryClient = useQueryClient();
  const [filters, setFilters] = useState<QueueFilters>({ ...DEFAULT_FILTERS, sourceId: initialSourceId });
  const [selectedId, setSelectedId] = useState<string | null>(initialClipId);
  const [checked, setChecked] = useState<Set<string>>(new Set());
  const [editOpen, setEditOpen] = useState(false);
  const [focusEnd, setFocusEnd] = useState(false);
  const [viewVersionId, setViewVersionId] = useState<string | null>(null);
  const [rejectReason, setRejectReason] = useState("");
  const [outputErrors, setOutputErrors] = useState<Record<string, string>>({});
  const [recutError, setRecutError] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState<ClipVersion | null>(null);
  const [reviewed, setReviewed] = useState(0);
  const [override, setOverride] = useState<{
    id: string;
    title: string;
    prev: ClipStatus;
    failed: RuleResult[];
    error: string | null;
  } | null>(null);
  const videoRef = useRef<HTMLVideoElement>(null);
  const focusRef = useRef<HTMLDivElement>(null);

  const queue = useInfiniteQuery({
    queryKey: clipKeys.queue(filters),
    queryFn: ({ pageParam }) => fetchQueuePage(filters, pageParam),
    initialPageParam: 0,
    getNextPageParam: (last, all) => {
      const loaded = all.reduce((n, p) => n + p.items.length, 0);
      return loaded < last.total ? loaded : undefined;
    },
  });

  const items: QueueClip[] = useMemo(() => {
    const seen = new Set<string>();
    const out: QueueClip[] = [];
    for (const page of queue.data?.pages ?? []) {
      for (const c of page.items) {
        if (!seen.has(c.id)) {
          seen.add(c.id);
          out.push(c);
        }
      }
    }
    return out;
  }, [queue.data]);
  const total = queue.data?.pages[0]?.total ?? 0;

  const activeId = selectedId ?? items[0]?.id ?? null;
  const index = items.findIndex((c) => c.id === activeId);
  const summary = index >= 0 ? items[index] : null;

  const detail = useQuery({
    queryKey: clipKeys.detail(activeId ?? ""),
    queryFn: () => fetchClip(activeId!),
    enabled: !!activeId,
    refetchInterval: (q) => (q.state.data?.versions.some(isRenderActive) ? 2000 : false),
  });

  // When a render finishes, refresh the queue so thumbnails and render badges update.
  const wasActive = useRef(false);
  const rendering = !!detail.data?.versions.some(isRenderActive);
  useEffect(() => {
    if (wasActive.current && !rendering) {
      queryClient.invalidateQueries({ queryKey: ["clips", "queue"] });
      setViewVersionId(null);
    }
    wasActive.current = rendering;
  }, [rendering, queryClient]);

  // Load the next page before the owner reaches the end of the list.
  const { hasNextPage, isFetchingNextPage, fetchNextPage } = queue;
  useEffect(() => {
    if (index >= 0 && index >= items.length - 5 && hasNextPage && !isFetchingNextPage) void fetchNextPage();
  }, [index, items.length, hasNextPage, isFetchingNextPage, fetchNextPage]);

  const select = useCallback((id: string | null) => {
    setSelectedId(id);
    setViewVersionId(null);
    setRejectReason("");
    setRecutError(null);
  }, []);

  const go = useCallback(
    (delta: 1 | -1) => {
      if (items.length === 0) return;
      const i = index < 0 ? (delta > 0 ? 0 : items.length - 1) : index + delta;
      const next = items[i];
      if (next) select(next.id);
    },
    [items, index, select],
  );

  const refreshQueue = () => queryClient.invalidateQueries({ queryKey: ["clips", "queue"] });

  const decide = useMutation({
    mutationFn: ({
      id,
      status,
      reason,
      overrideReason,
    }: {
      id: string;
      status: ClipStatus;
      reason?: string;
      overrideReason?: string;
      title: string;
      prev: ClipStatus;
    }) =>
      patchClip(id, {
        status,
        ...(status === "rejected" ? { reject_reason: reason?.trim() || null } : {}),
        ...(overrideReason ? { override_reason: overrideReason } : {}),
      }),
    onSuccess: (data, v) => {
      setOverride(null);
      queryClient.setQueryData(clipKeys.detail(v.id), data);
      setOutputErrors((m) => {
        const next = { ...m };
        if (data.output_error) next[v.id] = data.output_error;
        else delete next[v.id];
        return next;
      });
      refreshQueue();
      setReviewed((n) => n + 1);
      const label = v.status === "kept" ? "Kept" : "Rejected";
      if (data.output_error) {
        toast.error(`${label} "${v.title}", but copying to the output folder failed: ${data.output_error}`);
      } else {
        toast.success(
          v.status === "kept" && data.output_state === "copied"
            ? `Kept "${v.title}" and copied it to the output folder.`
            : `${label} "${v.title}".`,
          { action: { label: "Undo", onClick: () => undo.mutate({ id: v.id, status: v.prev }) } },
        );
      }
    },
    onError: (err, v) => {
      if (err instanceof KeepBlockedError) {
        // Keep is blocked by the campaign checks: go back to this clip and ask for a reason.
        setSelectedId(v.id);
        setViewVersionId(null);
        setOverride((cur) => ({
          id: v.id,
          title: v.title,
          prev: v.prev,
          failed: err.failedRules,
          // A second refusal while the dialog is open means the reason did not go through.
          error: cur && v.overrideReason ? describeApiError("Keeping with an override", err) : null,
        }));
        return;
      }
      if (override && v.overrideReason) {
        setOverride({ ...override, error: describeApiError("Keeping with an override", err) });
        return;
      }
      toast.error(describeApiError(`Saving the decision for "${v.title}"`, err));
    },
  });

  const undo = useMutation({
    mutationFn: ({ id, status }: { id: string; status: ClipStatus }) => patchClip(id, { status }),
    onSuccess: (data) => {
      queryClient.setQueryData(clipKeys.detail(data.id), data);
      refreshQueue();
      setReviewed((n) => Math.max(0, n - 1));
    },
    onError: (err) => toast.error(describeApiError("Undo", err)),
  });

  const decideCurrent = useCallback(
    (status: "kept" | "rejected") => {
      const clip = detail.data;
      if (!clip || decide.isPending) return;
      const title = clipTitle(clip);
      const nextId = items[index + 1]?.id ?? items[index - 1]?.id ?? null;
      decide.mutate({ id: clip.id, status, reason: rejectReason, title, prev: clip.status });
      // Move on right away; the request finishes in the background.
      if (index >= 0) select(nextId);
      // Keep the keyboard flow: a focused button would swallow Space.
      (document.activeElement as HTMLElement | null)?.blur?.();
      focusRef.current?.focus({ preventScroll: true });
    },
    [detail.data, decide, items, index, rejectReason, select],
  );

  const togglePlay = useCallback(() => {
    const v = videoRef.current;
    if (!v) return;
    if (v.paused) (v.play() as Promise<void> | undefined)?.catch?.(() => undefined);
    else v.pause();
  }, []);

  const adjustEnd = useCallback(() => {
    setEditOpen(true);
    setFocusEnd(true);
  }, []);
  const handleFocusEndDone = useCallback(() => setFocusEnd(false), []);

  const onAction = useCallback(
    (a: ReviewAction) => {
      if (a === "keep") decideCurrent("kept");
      else if (a === "reject") decideCurrent("rejected");
      else if (a === "next") go(1);
      else if (a === "prev") go(-1);
      else if (a === "toggle-play") togglePlay();
      else if (a === "edit") setEditOpen((o) => !o);
      else if (a === "adjust-end") adjustEnd();
    },
    [decideCurrent, go, togglePlay, adjustEnd],
  );
  useReviewShortcuts(onAction, !confirmDelete && !override);

  const submitOverride = (reason: string) => {
    if (!override || decide.isPending) return;
    const at = items.findIndex((c) => c.id === override.id);
    const nextId = items[at + 1]?.id ?? items[at - 1]?.id ?? null;
    decide.mutate(
      {
        id: override.id,
        status: "kept",
        overrideReason: reason,
        title: override.title,
        prev: override.prev,
      },
      { onSuccess: () => at >= 0 && select(nextId) },
    );
  };

  const recut = useMutation({
    mutationFn: (req: RecutRequest) => recutClip(activeId!, req),
    onSuccess: (v) => {
      setRecutError(null);
      setViewVersionId(null);
      queryClient.invalidateQueries({ queryKey: clipKeys.detail(v.clip_id) });
      refreshQueue();
      toast.success(`Re-cut queued as version ${v.version}.`);
    },
    onError: (err) => setRecutError(describeApiError("Re-cut", err)),
  });

  const retry = useMutation({
    mutationFn: (id: string) => retryVersion(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: clipKeys.detail(activeId ?? "") });
      toast.success("Render queued again.");
    },
    onError: (err) => toast.error(describeApiError("Retrying the render", err)),
  });

  const remove = useMutation({
    mutationFn: (id: string) => deleteVersion(id),
    onSuccess: () => {
      setConfirmDelete(null);
      setViewVersionId(null);
      queryClient.invalidateQueries({ queryKey: clipKeys.detail(activeId ?? "") });
      refreshQueue();
      toast.success("Version deleted.");
    },
    onError: (err) => toast.error(describeApiError("Deleting the version", err)),
  });

  const toggleChecked = (id: string) =>
    setChecked((s) => {
      const n = new Set(s);
      if (n.has(id)) n.delete(id);
      else n.add(id);
      return n;
    });

  const readyCount = (ids: Set<string>) =>
    items.filter((c) => ids.has(c.id) && c.current_version?.render_status === "done").length;
  const selectedZip = checked.size > 0 && readyCount(checked) > 0 ? zipUrl({ clipIds: [...checked] }) : null;
  const keptZip = filters.sourceId ? zipUrl({ sourceId: filters.sourceId, status: "kept" }) : null;

  const setFiltersAndReset = (f: QueueFilters) => {
    setFilters(f);
    select(null);
    setChecked(new Set());
  };

  // ---- body
  let main: React.ReactNode;
  if (queue.isError) {
    main = (
      <div className="space-y-2">
        <p role="alert" className="text-destructive text-sm">
          {describeApiError("Loading the review queue", queue.error)}
        </p>
        <Button variant="outline" onClick={() => queue.refetch()}>
          Try again
        </Button>
      </div>
    );
  } else if (queue.isPending) {
    main = <Skeleton className="h-96" />;
  } else if (!activeId) {
    main = (
      <div className="space-y-2 rounded-md border border-dashed p-8 text-center">
        <p className="font-medium">
          {filters.statuses.length === 1 && filters.statuses[0] === "to_review"
            ? "Nothing left to review."
            : "No clips match these filters."}
        </p>
        <p className="text-muted-foreground text-sm">
          Add a video on the Videos page, wait for its clips to render, or widen the filters on the left.
        </p>
        <Link href="/videos" className={cn(buttonVariants({ variant: "outline" }))}>
          Go to Videos
        </Link>
      </div>
    );
  } else if (detail.isError) {
    main = (
      <div className="space-y-2">
        <p role="alert" className="text-destructive text-sm">
          {describeApiError("Loading the clip", detail.error)}
        </p>
        <Button variant="outline" onClick={() => detail.refetch()}>
          Try again
        </Button>
      </div>
    );
  } else if (detail.isPending || !detail.data) {
    main = (
      <div className="grid gap-6 xl:grid-cols-[22rem_1fr]">
        <Skeleton className="aspect-[9/16] max-h-[60vh]" />
        <div className="space-y-3">
          <Skeleton className="h-8 w-2/3" />
          <Skeleton className="h-20" />
        </div>
      </div>
    );
  } else {
    const clip: ClipDetail = detail.data;
    main = (
      <ClipFocus
        clip={clip}
        sourceName={summary?.source_name ?? null}
        hook={summary?.hook ?? null}
        reason={summary?.reason ?? null}
        viewVersionId={viewVersionId}
        onViewVersion={setViewVersionId}
        videoRef={videoRef}
        rejectReason={rejectReason}
        onRejectReason={setRejectReason}
        onKeep={() => decideCurrent("kept")}
        onReject={() => decideCurrent("rejected")}
        deciding={decide.isPending}
        editOpen={editOpen}
        onToggleEdit={() => setEditOpen((o) => !o)}
        onAdjustEnd={adjustEnd}
        focusEnd={focusEnd}
        onFocusEndHandled={handleFocusEndDone}
        recutting={recut.isPending}
        recutError={recutError}
        onRecut={(req) => recut.mutate(req)}
        onRetryVersion={(id) => retry.mutate(id)}
        retryingVersionId={retry.isPending ? (retry.variables ?? null) : null}
        onDeleteVersion={setConfirmDelete}
        deletingVersionId={remove.isPending ? (remove.variables ?? null) : null}
        outputError={outputErrors[clip.id] ?? null}
      />
    );
  }

  return (
    <div className="mx-auto max-w-7xl space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-2">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Review</h1>
          <p className="text-muted-foreground text-sm" aria-live="polite">
            {queue.isPending ? "Loading..." : `${total} clip${total === 1 ? "" : "s"} in the queue`}
            {reviewed > 0 && ` · ${reviewed} decided this session`}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {keptZip && (
            <a href={keptZip} download className={cn(buttonVariants({ variant: "outline", size: "sm" }))}>
              Download kept as ZIP
            </a>
          )}
          {selectedZip && (
            <a href={selectedZip} download className={cn(buttonVariants({ variant: "outline", size: "sm" }))}>
              Download selected as ZIP ({checked.size})
            </a>
          )}
        </div>
      </div>
      <ShortcutHelp />

      <div className="grid gap-6 lg:grid-cols-[18rem_minmax(0,1fr)]">
        <aside className="space-y-4" aria-label="Queue">
          <QueueFiltersBar filters={filters} onChange={setFiltersAndReset} />
          {queue.isPending ? (
            <div className="space-y-2">
              <Skeleton className="h-16" />
              <Skeleton className="h-16" />
              <Skeleton className="h-16" />
            </div>
          ) : (
            items.length > 0 && (
              <QueueList
                items={items}
                selectedId={activeId}
                checked={checked}
                onSelect={select}
                onToggleChecked={toggleChecked}
                hasMore={!!hasNextPage}
                loadingMore={isFetchingNextPage}
                onLoadMore={() => void fetchNextPage()}
                total={total}
              />
            )
          )}
          {!queue.isPending && items.length > 0 && !filters.sourceId && (
            <p className="text-muted-foreground text-xs">
              Pick a video to download all its kept clips, or tick clips to download a selection.
            </p>
          )}
        </aside>
        <div ref={focusRef} tabIndex={-1} className="min-w-0 outline-none" aria-label="Current clip">
          {main}
        </div>
      </div>

      <OverrideDialog
        open={override !== null}
        clipTitle={override?.title ?? ""}
        failed={override?.failed ?? []}
        pending={decide.isPending}
        error={override?.error ?? null}
        onCancel={() => setOverride(null)}
        onSubmit={submitOverride}
      />

      <Dialog
        open={confirmDelete !== null}
        onOpenChange={(o) => !o && setConfirmDelete(null)}
        dismissible={!remove.isPending}
        title={confirmDelete ? `Delete version ${confirmDelete.version}?` : "Delete version?"}
        description="The rendered file for this version is removed. The other versions are not affected."
      >
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={() => setConfirmDelete(null)} disabled={remove.isPending}>
            Cancel
          </Button>
          <Button
            variant="destructive"
            disabled={remove.isPending}
            onClick={() => confirmDelete && remove.mutate(confirmDelete.id)}
          >
            {remove.isPending ? "Deleting..." : "Delete version"}
          </Button>
        </div>
      </Dialog>
    </div>
  );
}
