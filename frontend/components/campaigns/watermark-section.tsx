"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { toast } from "sonner";

import {
  WatermarkSettingsFields,
  watermarkSettingsError,
} from "@/components/campaigns/watermark-settings-fields";
import { WatermarkPreview } from "@/components/campaigns/watermark-preview";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  apiHref,
  campaignKeys,
  deleteCampaignWatermark,
  updateCampaignWatermark,
  uploadCampaignWatermark,
  type Campaign,
} from "@/lib/api/campaigns";
import { describeApiError } from "@/lib/api/errors";
import type { WatermarkSettings } from "@/lib/campaigns";

export const WATERMARK_ACCEPT = ".png,.webp,.jpg,.jpeg";

export function WatermarkSection({ campaign }: { campaign: Campaign }) {
  const queryClient = useQueryClient();
  const input = useRef<HTMLInputElement>(null);
  const [settings, setSettings] = useState<WatermarkSettings>(campaign.watermark.settings);
  const [error, setError] = useState<string | null>(null);
  const wm = campaign.watermark;
  const settingsError = watermarkSettingsError(settings);
  const changed = JSON.stringify(settings) !== JSON.stringify(wm.settings);

  const done = (c: Campaign) => {
    setError(null);
    queryClient.setQueryData(campaignKeys.detail(c.id), c);
    void queryClient.invalidateQueries({ queryKey: campaignKeys.all });
  };
  const upload = useMutation({
    mutationFn: (file: File) => uploadCampaignWatermark(campaign.id, file),
    onSuccess: (c) => {
      done(c);
      setSettings(c.watermark.settings);
      if (input.current) input.current.value = "";
      toast.success(
        "Watermark uploaded. Existing clips keep their old watermark; the next re-cut uses this one.",
      );
    },
    onError: (err) =>
      setError(
        `${describeApiError("Uploading the watermark", err)} Use a PNG, WEBP or JPG image up to 5 MB.`,
      ),
  });
  const save = useMutation({
    mutationFn: () => updateCampaignWatermark(campaign.id, settings),
    onSuccess: (c) => {
      done(c);
      toast.success("Watermark settings saved.");
    },
    onError: (err) => setError(describeApiError("Saving the watermark settings", err)),
  });
  const remove = useMutation({
    mutationFn: () => deleteCampaignWatermark(campaign.id),
    onSuccess: (c) => {
      done(c);
      toast.success("Watermark removed.");
    },
    onError: (err) => setError(describeApiError("Removing the watermark", err)),
  });
  const busy = upload.isPending || save.isPending || remove.isPending;

  return (
    <section aria-label="Watermark" className="flex flex-wrap gap-6">
      <div className="space-y-2">
        <WatermarkPreview imageUrl={apiHref(wm.url, campaign.updated_at)} settings={settings} />
        <p className="text-muted-foreground max-w-44 text-xs">
          Preview on a 9:16 frame. The real watermark is burned in above the captions and headline.
        </p>
      </div>
      <div className="min-w-0 flex-1 space-y-4" style={{ minWidth: "16rem" }}>
        <div className="space-y-1">
          <Label htmlFor="watermark-file">{wm.present ? "Replace the image" : "Watermark image"}</Label>
          <Input
            id="watermark-file"
            ref={input}
            type="file"
            accept={WATERMARK_ACCEPT}
            disabled={busy}
            className="max-w-sm"
            onChange={(e) => {
              const file = e.target.files?.[0];
              if (file) upload.mutate(file);
            }}
          />
          <p className="text-muted-foreground text-xs">
            PNG or WEBP with transparency, or JPG, up to 5 MB. Transparent borders are trimmed automatically, so the width applies to the visible logo.
            {wm.present && wm.filename ? ` Current: ${wm.filename}.` : " No watermark yet."}
          </p>
        </div>
        <WatermarkSettingsFields
          idPrefix="campaign-wm"
          value={settings}
          onChange={setSettings}
          disabled={busy}
        />
        {settingsError && (
          <p role="alert" className="text-destructive text-sm">
            {settingsError}
          </p>
        )}
        {error && (
          <p role="alert" className="text-destructive text-sm">
            {error}
          </p>
        )}
        <div className="flex flex-wrap gap-2">
          <Button type="button" disabled={busy || !changed || !!settingsError} onClick={() => save.mutate()}>
            {save.isPending ? "Saving..." : "Save settings"}
          </Button>
          {wm.present && (
            <Button type="button" variant="destructive" disabled={busy} onClick={() => remove.mutate()}>
              {remove.isPending ? "Removing..." : "Delete watermark"}
            </Button>
          )}
        </div>
      </div>
    </section>
  );
}
