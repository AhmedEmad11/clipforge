"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";

import { Select } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { campaignKeys, fetchCampaigns, type CampaignSummary } from "@/lib/api/campaigns";
import { describeApiError } from "@/lib/api/errors";

/** Options for the picker: active campaigns, plus the current one even when it has ended. */
export function pickerOptions(all: CampaignSummary[], currentId: string | null): CampaignSummary[] {
  return all
    .filter((c) => c.status === "active" || c.id === currentId)
    .sort((a, b) => a.name.localeCompare(b.name));
}

/** Campaign select for the import forms and the video page (FR-CMP-04). */
export function CampaignPicker({
  idPrefix = "campaign",
  value,
  onChange,
  disabled,
}: {
  idPrefix?: string;
  value: string | null;
  onChange: (campaign: CampaignSummary | null) => void;
  disabled?: boolean;
}) {
  const list = useQuery({
    queryKey: campaignKeys.list(null),
    queryFn: () => fetchCampaigns(null),
    staleTime: 30_000,
  });
  const options = pickerOptions(list.data ?? [], value);
  return (
    <div className="space-y-1.5">
      <Label htmlFor={`${idPrefix}-select`}>Campaign (optional)</Label>
      <Select
        id={`${idPrefix}-select`}
        value={value ?? ""}
        disabled={disabled || list.isPending}
        onChange={(e) => onChange(options.find((c) => c.id === e.target.value) ?? null)}
      >
        <option value="">No campaign</option>
        {options.map((c) => (
          <option key={c.id} value={c.id}>
            {c.name}
            {c.status === "ended" ? " (ended)" : ""}
          </option>
        ))}
      </Select>
      {list.isError ? (
        <p role="alert" className="text-destructive text-xs">
          {describeApiError("Loading the campaigns", list.error)} The video can still be added without one.
        </p>
      ) : (
        <p className="text-muted-foreground text-xs">
          Rules, length limits and the watermark of the campaign apply to this video.{" "}
          <Link href="/campaigns" className="underline">
            Manage campaigns
          </Link>
        </p>
      )}
    </div>
  );
}
