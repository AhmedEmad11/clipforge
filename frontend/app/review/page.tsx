import { Suspense } from "react";

import { ReviewPageClient } from "@/components/review/review-page-client";

export const metadata = { title: "Review | ClipForge" };

export default function Page() {
  return (
    <Suspense fallback={<p className="text-muted-foreground text-sm">Loading...</p>}>
      <ReviewPageClient />
    </Suspense>
  );
}
