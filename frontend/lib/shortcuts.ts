export type ReviewAction = "keep" | "reject" | "next" | "prev" | "toggle-play" | "edit" | "adjust-end";

/** Keys that run a review action (FR-REV-06). The help hint is built from this list. */
export const SHORTCUT_HELP: { keys: string; action: ReviewAction; label: string }[] = [
  { keys: "K", action: "keep", label: "Keep" },
  { keys: "R", action: "reject", label: "Reject" },
  { keys: "J / →", action: "next", label: "Next clip" },
  { keys: "↑ / ←", action: "prev", label: "Previous clip" },
  { keys: "Space", action: "toggle-play", label: "Play / pause" },
  { keys: "E", action: "edit", label: "Edit panel" },
  { keys: "A", action: "adjust-end", label: "Adjust end" },
];

const KEY_ACTIONS: Record<string, ReviewAction> = {
  k: "keep",
  r: "reject",
  j: "next",
  ArrowRight: "next",
  ArrowDown: "next",
  ArrowUp: "prev",
  ArrowLeft: "prev",
  " ": "toggle-play",
  e: "edit",
  a: "adjust-end",
};

/** True for elements where typing or native key handling must win over shortcuts. */
export function isTypingTarget(el: EventTarget | null): boolean {
  if (!(el instanceof HTMLElement)) return false;
  if (el.isContentEditable) return true;
  const tag = el.tagName;
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT";
}

/** Map a keydown to an action, or null when it must be left alone. */
export function reviewActionFor(
  e: Pick<KeyboardEvent, "key" | "ctrlKey" | "metaKey" | "altKey" | "target">,
): ReviewAction | null {
  if (e.ctrlKey || e.metaKey || e.altKey) return null;
  if (isTypingTarget(e.target)) return null;
  const key = e.key.length === 1 ? e.key.toLowerCase() : e.key;
  const action = KEY_ACTIONS[key] ?? null;
  // Space and Enter activate a focused button or link natively; do not hijack them.
  if (
    action === "toggle-play" &&
    e.target instanceof HTMLElement &&
    e.target.closest("button, a, summary, [role=button]")
  ) {
    return null;
  }
  return action;
}
