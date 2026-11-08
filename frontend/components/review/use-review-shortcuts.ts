"use client";

import { useEffect, useRef } from "react";

import { reviewActionFor, type ReviewAction } from "@/lib/shortcuts";

/** Window-level shortcuts; ignored while typing in a field or when a modifier is held. */
export function useReviewShortcuts(handler: (action: ReviewAction) => void, enabled = true) {
  const ref = useRef(handler);
  useEffect(() => {
    ref.current = handler;
  });
  useEffect(() => {
    if (!enabled) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.defaultPrevented || e.repeat) return;
      const action = reviewActionFor(e);
      if (!action) return;
      e.preventDefault();
      ref.current(action);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [enabled]);
}
