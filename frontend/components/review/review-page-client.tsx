"use client";

import { useSearchParams } from "next/navigation";

import { ReviewView } from "@/components/review/review-view";

/** Reads ?clip= (deep link from the video page) and ?source=. */
export function ReviewPageClient() {
  const params = useSearchParams();
  return <ReviewView initialClipId={params.get("clip")} initialSourceId={params.get("source")} />;
}
