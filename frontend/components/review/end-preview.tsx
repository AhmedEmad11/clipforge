"use client";

import { useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { mediaUrl } from "@/lib/api/sources";
import { formatClock } from "@/lib/boundary";

export const PREVIEW_LEAD_S = 4;

/** Plays the source video from a few seconds before the pending end up to the end. */
export function EndPreview({ sourceId, endS, startS }: { sourceId: string; endS: number; startS: number }) {
  const [open, setOpen] = useState(false);
  const [failed, setFailed] = useState(false);
  const [request, setRequest] = useState(0);
  const ref = useRef<HTMLVideoElement>(null);
  const from = Math.max(0, startS, endS - PREVIEW_LEAD_S);

  useEffect(() => {
    const v = ref.current;
    if (!open || request === 0 || !v) return;
    const start = () => {
      v.currentTime = from;
      (v.play() as Promise<void> | undefined)?.catch?.(() => undefined);
    };
    if (v.readyState >= 1) start();
    else v.addEventListener("loadedmetadata", start, { once: true });
    return () => v.removeEventListener("loadedmetadata", start);
    // Only a new click restarts the preview.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [request, open]);

  return (
    <div className="space-y-2">
      <Button
        type="button"
        size="sm"
        variant="outline"
        onClick={() => {
          setOpen(true);
          setFailed(false);
          setRequest((n) => n + 1);
        }}
      >
        Preview ending
      </Button>
      <span className="text-muted-foreground ml-2 text-xs">
        Plays the original video {formatClock(from)} to {formatClock(endS)}, so you can hear whether the
        sentence finishes.
      </span>
      {open && (
        <video
          ref={ref}
          src={mediaUrl(sourceId)}
          controls
          preload="metadata"
          aria-label="Ending preview"
          className="aspect-video w-full max-w-sm rounded-md bg-black"
          onTimeUpdate={(e) => {
            const v = e.currentTarget;
            if (!v.paused && v.currentTime >= endS) v.pause();
          }}
          onError={() => setFailed(true)}
        />
      )}
      {failed && (
        <p role="alert" className="text-destructive text-xs">
          The original video could not be loaded, so there is no preview. Check that the source file still
          exists on the Videos page.
        </p>
      )}
    </div>
  );
}
