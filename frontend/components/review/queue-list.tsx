"use client";

import { useEffect, useRef } from "react";

import { ClipStatusBadge } from "@/components/clips/clip-status-badge";
import { RenderBadge } from "@/components/clips/render-status";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { clipTitle, mediaHref, type QueueClip } from "@/lib/api/clips";
import { cn } from "@/lib/utils";

interface Props {
  items: QueueClip[];
  selectedId: string | null;
  checked: Set<string>;
  onSelect: (id: string) => void;
  onToggleChecked: (id: string) => void;
  hasMore: boolean;
  loadingMore: boolean;
  onLoadMore: () => void;
  total: number;
}

export function QueueList({
  items,
  selectedId,
  checked,
  onSelect,
  onToggleChecked,
  hasMore,
  loadingMore,
  onLoadMore,
  total,
}: Props) {
  const listRef = useRef<HTMLUListElement>(null);
  useEffect(() => {
    if (!selectedId) return;
    listRef.current
      ?.querySelector<HTMLElement>(`[data-clip-id="${selectedId}"]`)
      ?.scrollIntoView?.({ block: "nearest" });
  }, [selectedId]);

  return (
    <div className="space-y-2">
      <ul ref={listRef} aria-label="Review queue" className="max-h-[70vh] space-y-1.5 overflow-y-auto pr-1">
        {items.map((c) => {
          const v = c.current_version;
          const selected = c.id === selectedId;
          return (
            <li
              key={c.id}
              data-clip-id={c.id}
              className={cn(
                "flex items-center gap-2 rounded-md border p-1.5",
                selected && "border-primary ring-primary/40 ring-2",
              )}
            >
              <input
                type="checkbox"
                aria-label={`Select ${clipTitle(c)} for ZIP download`}
                checked={checked.has(c.id)}
                onChange={() => onToggleChecked(c.id)}
              />
              <button
                type="button"
                aria-current={selected ? "true" : undefined}
                onClick={() => onSelect(c.id)}
                className="focus-visible:ring-ring flex min-w-0 flex-1 items-center gap-2 rounded-sm text-left focus-visible:ring-2 focus-visible:outline-none"
              >
                {v?.thumbnail_url ? (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img
                    src={mediaHref(v.thumbnail_url)}
                    alt=""
                    loading="lazy"
                    className="bg-muted h-14 w-8 shrink-0 rounded object-cover"
                  />
                ) : (
                  <span className="bg-muted h-14 w-8 shrink-0 rounded" aria-hidden />
                )}
                <span className="min-w-0 flex-1 space-y-0.5">
                  <span className="block truncate text-sm font-medium">{clipTitle(c)}</span>
                  <span className="text-muted-foreground block truncate text-xs">{c.source_name}</span>
                  {c.campaign_name && (
                    <Badge
                      variant="outline"
                      className="max-w-full truncate"
                      title={`Campaign: ${c.campaign_name}`}
                    >
                      {c.campaign_name}
                    </Badge>
                  )}
                  <span className="flex flex-wrap items-center gap-1">
                    {c.score != null && (
                      <span
                        className="text-xs font-semibold tabular-nums"
                        aria-label={`Score ${Math.round(c.score)}`}
                      >
                        {Math.round(c.score)}
                      </span>
                    )}
                    <ClipStatusBadge status={c.status} />
                    {v && v.render_status !== "done" && <RenderBadge status={v.render_status} />}
                  </span>
                </span>
              </button>
            </li>
          );
        })}
      </ul>
      <div className="flex items-center justify-between text-xs">
        <span className="text-muted-foreground">
          Showing {items.length} of {total}
        </span>
        {hasMore && (
          <Button size="sm" variant="outline" disabled={loadingMore} onClick={onLoadMore}>
            {loadingMore ? "Loading..." : "Load more"}
          </Button>
        )}
      </div>
    </div>
  );
}
