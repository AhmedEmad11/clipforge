"use client";

import { useCallback, useEffect, useRef, useState } from "react";

export interface PlayRange {
  id: string;
  start: number;
  end: number;
}

/** Tolerance when deciding that a seek was ours and not the user's. */
const SEEK_EPS = 0.75;

/**
 * Play [start, end] of the video: seek, play, and pause at the end. A later seek by the
 * user (outside the range) or a pause clears the stop point, so it cannot trigger later.
 */
export function usePlayRange(
  videoRef: React.RefObject<HTMLVideoElement | null>,
  /** The player is mounted (re-attach listeners when it appears). */
  mounted: boolean,
) {
  const [playing, setPlaying] = useState<PlayRange | null>(null);
  const rangeRef = useRef<PlayRange | null>(null);

  const clear = useCallback(() => {
    rangeRef.current = null;
    setPlaying(null);
  }, []);

  const play = useCallback(
    (range: PlayRange) => {
      const video = videoRef.current;
      if (!video) return;
      rangeRef.current = range;
      setPlaying(range);
      video.currentTime = range.start;
      const p = video.play() as Promise<void> | undefined;
      p?.catch?.(() => undefined);
    },
    [videoRef],
  );

  useEffect(() => {
    const video = videoRef.current;
    if (!video) return;
    const onTime = () => {
      const r = rangeRef.current;
      if (!r) return;
      if (video.currentTime >= r.end) {
        // Clear first so our own pause event is not treated as a user action twice.
        rangeRef.current = null;
        video.pause();
        setPlaying(null);
      } else if (video.currentTime < r.start - SEEK_EPS) {
        clear();
      }
    };
    const onSeeking = () => {
      const r = rangeRef.current;
      if (!r) return;
      if (Math.abs(video.currentTime - r.start) > SEEK_EPS) clear();
    };
    const onPause = () => clear();
    video.addEventListener("timeupdate", onTime);
    video.addEventListener("seeking", onSeeking);
    video.addEventListener("pause", onPause);
    video.addEventListener("ended", onPause);
    return () => {
      video.removeEventListener("timeupdate", onTime);
      video.removeEventListener("seeking", onSeeking);
      video.removeEventListener("pause", onPause);
      video.removeEventListener("ended", onPause);
    };
  }, [videoRef, clear, mounted]);

  return { playing, play, clear };
}
