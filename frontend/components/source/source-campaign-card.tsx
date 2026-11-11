"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";

import { CampaignPicker } from "@/components/campaigns/campaign-picker";
import { WatermarkModeFields } from "@/components/campaigns/watermark-mode-fields";
import { watermarkSettingsError } from "@/components/campaigns/watermark-settings-fields";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { apiHref, campaignKeys } from "@/lib/api/campaigns";
import { describeApiError } from "@/lib/api/errors";
import {
  deleteSourceWatermark,
  sourceKeys,
  updateSource,
  uploadSourceWatermark,
  type SourceDetail,
  type WatermarkMode,
} from "@/lib/api/sources";
import type { WatermarkSettings } from "@/lib/campaigns";

/** Campaign and watermark choice of a video (FR-CMP-04, FR-CMP-06). */
export function SourceCampaignCard({ source }: { source: SourceDetail }) {
  const queryClient = useQueryClient();
  const saved = source.custom_watermark;
  const [settings, setSettings] = useState<WatermarkSettings>(saved.settings);
  const [file, setFile] = useState<File | null>(null);
  const [error, setError] = useState<string | null>(null);

  const done = (data: SourceDetail) => {
    setError(null);
    queryClient.setQueryData(sourceKeys.detail(source.id), data);
    void queryClient.invalidateQueries({ queryKey: sourceKeys.list() });
    void queryClient.invalidateQueries({ queryKey: campaignKeys.all });
  };
  const note = "Clips that are already rendered keep their watermark; the next re-cut uses the new one.";

  const change = useMutation({
    mutationFn: (body: Parameters<typeof updateSource>[1]) => updateSource(source.id, body),
    onSuccess: (data) => {
      done(data);
      toast.success(`Saved. ${note}`);
    },
    onError: (err) =>
      setError(`${describeApiError("Saving the campaign settings", err)} Reload the page and try again.`),
  });

  const saveCustom = useMutation({
    mutationFn: async () => {
      let data = await updateSource(source.id, { watermark_settings: settings });
      if (file) data = await uploadSourceWatermark(source.id, file);
      return data;
    },
    onSuccess: (data) => {
      done(data);
      setFile(null);
      toast.success(`Watermark saved. ${note}`);
    },
    onError: (err) =>
      setError(`${describeApiError("Saving the watermark", err)} Use a PNG, WEBP or JPG image up to 5 MB.`),
  });

  const removeImage = useMutation({
    mutationFn: () => deleteSourceWatermark(source.id),
    onSuccess: (data) => {
      done(data);
      toast.success("Watermark image removed.");
    },
    onError: (err) => setError(describeApiError("Removing the watermark image", err)),
  });

  const busy = change.isPending || saveCustom.isPending || removeImage.isPending;
  const hasCampaign = !!source.campaign_id;
  const showWatermark = hasCampaign || source.watermark_mode !== "campaign";
  const settingsError = watermarkSettingsError(settings);
  const settingsChanged = JSON.stringify(settings) !== JSON.stringify(saved.settings);

  return (
    <Card>
      <CardHeader>
        <CardTitle>Campaign</CardTitle>
        <CardDescription>
          The campaign&apos;s rules, length limits and watermark apply to this video&apos;s clips.
        </CardDescription>
      </CardHeader>
      <CardContent className="max-w-2xl space-y-4">
        <CampaignPicker
          idPrefix="source-campaign"
          value={source.campaign_id}
          disabled={busy}
          onChange={(c) => change.mutate({ campaign_id: c?.id ?? null })}
        />
        {showWatermark && (
          <WatermarkModeFields
            idPrefix="source"
            mode={source.watermark_mode}
            onModeChange={(m: WatermarkMode) => change.mutate({ watermark_mode: m })}
            settings={settings}
            onSettingsChange={setSettings}
            file={file}
            onFileChange={setFile}
            existingImageUrl={apiHref(saved.url, source.updated_at)}
            existingFilename={saved.filename}
            disabled={busy}
          />
        )}
        {source.watermark_mode === "custom" && (
          <div className="flex flex-wrap gap-2">
            <Button
              type="button"
              disabled={busy || !!settingsError || (!file && !settingsChanged)}
              onClick={() => saveCustom.mutate()}
            >
              {saveCustom.isPending ? "Saving..." : "Save watermark"}
            </Button>
            {saved.present && (
              <Button type="button" variant="outline" disabled={busy} onClick={() => removeImage.mutate()}>
                Remove image
              </Button>
            )}
          </div>
        )}
        {error && (
          <p role="alert" className="text-destructive text-sm">
            {error}
          </p>
        )}
        <p className="text-muted-foreground text-xs">{note}</p>
      </CardContent>
    </Card>
  );
}
