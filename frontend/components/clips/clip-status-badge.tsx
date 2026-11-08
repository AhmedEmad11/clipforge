import { Badge } from "@/components/ui/badge";
import { STATUS_LABELS, type ClipStatus } from "@/lib/api/clips";

type Variant = React.ComponentProps<typeof Badge>["variant"];
const VARIANT: Record<ClipStatus, Variant> = {
  to_review: "outline",
  kept: "success",
  rejected: "destructive",
  posted: "default",
};

export function ClipStatusBadge({ status }: { status: ClipStatus }) {
  return <Badge variant={VARIANT[status]}>{STATUS_LABELS[status]}</Badge>;
}
