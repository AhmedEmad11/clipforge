"use client";

import { useEffect, useRef, useState } from "react";

import { cn } from "@/lib/utils";

interface ClipPlayerProps {
  src: string;
  poster?: string;
  label: string;
  /** Show the poster with a play button and only load the MP4 on click. */
  lazy?: boolean;
  /** Start playing when mounted (falls back to muted if the browser blocks sound). */
  autoPlay?: boolean;
  videoRef?: React.RefObject<HTMLVideoElement | null>;
  className?: string;
}

/** 9:16 player for a rendered clip. */
export function ClipPlayer({
  src,
  poster,
  label,
  lazy = false,
  autoPlay = false,
  videoRef,
  className,
}: ClipPlayerProps) {
  const [started, setStarted] = useState(!lazy);
  const localRef = useRef<HTMLVideoElement>(null);
  const ref = videoRef ?? localRef;
  const [mutedNote, setMutedNote] = useState(false);

  useEffect(() => {
    if (!started || !autoPlay) return;
    const video = ref.current;
    if (!video) return;
    setMutedNote(false);
    const p = video.play() as Promise<void> | undefined;
    p?.catch?.(() => {
      // Browsers block sound before the first interaction: retry muted.
      video.muted = true;
      setMutedNote(true);
      (video.play() as Promise<void> | undefined)?.catch?.(() => undefined);
    });
  }, [started, autoPlay, src, ref]);

  const frame = cn("relative aspect-[9/16] overflow-hidden rounded-md bg-black", className);

  if (!started) {
    return (
      <div className={frame}>
        {poster && (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={poster} alt="" loading="lazy" className="absolute inset-0 h-full w-full object-cover" />
        )}
        <button
          type="button"
          aria-label={`Play ${label}`}
          onClick={() => setStarted(true)}
          className="focus-visible:ring-ring absolute inset-0 flex items-center justify-center bg-black/30 text-white focus-visible:ring-2 focus-visible:outline-none"
        >
          <span aria-hidden className="rounded-full bg-black/60 px-4 py-2 text-lg">
            ▶
          </span>
        </button>
      </div>
    );
  }

  return (
    <div className={frame}>
      <video
        key={src}
        ref={ref}
        src={src}
        poster={poster}
        controls
        playsInline
        preload={lazy ? "auto" : "metadata"}
        aria-label={label}
        className="h-full w-full object-contain"
      />
      {mutedNote && (
        <span className="absolute top-2 left-2 rounded bg-black/70 px-2 py-0.5 text-xs text-white">
          Muted by the browser. Use the speaker control for sound.
        </span>
      )}
    </div>
  );
}
