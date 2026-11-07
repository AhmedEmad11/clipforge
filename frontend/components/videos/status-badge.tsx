import { Badge } from "@/components/ui/badge";

type Variant = React.ComponentProps<typeof Badge>["variant"];

const SOURCE_STATUS: Record<string, { label: string; variant: Variant }> = {
  uploading: { label: "Uploading", variant: "secondary" },
  downloading: { label: "Downloading", variant: "secondary" },
  processing: { label: "Processing", variant: "secondary" },
  ready: { label: "Ready", variant: "success" },
  failed: { label: "Failed", variant: "destructive" },
};

const STAGE_STATUS: Record<string, { label: string; variant: Variant }> = {
  queued: { label: "Queued", variant: "outline" },
  running: { label: "Running", variant: "secondary" },
  done: { label: "Done", variant: "success" },
  failed: { label: "Failed", variant: "destructive" },
};

// Status is always shown as text, so it is never conveyed by color alone.
export function StatusBadge({ status, kind = "source" }: { status: string; kind?: "source" | "stage" }) {
  const entry = (kind === "source" ? SOURCE_STATUS : STAGE_STATUS)[status] ?? {
    label: status,
    variant: "outline" as Variant,
  };
  return <Badge variant={entry.variant}>{entry.label}</Badge>;
}

export function stageLabel(stage: string): string {
  const words = stage.replace(/[_-]+/g, " ").trim();
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : stage;
}

export const PERMISSION_LABELS = {
  own_content: "My own content",
  campaign_or_creator_permission: "Campaign or creator permission",
  other: "Other",
} as const;
