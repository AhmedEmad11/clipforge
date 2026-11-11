"use client";

import { WatermarkPreview } from "@/components/campaigns/watermark-preview";
import {
  WatermarkSettingsFields,
  watermarkSettingsError,
} from "@/components/campaigns/watermark-settings-fields";
import { Input, Select } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import type { WatermarkSettings } from "@/lib/campaigns";
import { useEffect, useMemo } from "react";

import type { WatermarkMode } from "@/lib/api/sources";

export type { WatermarkMode };

export const WATERMARK_MODE_LABELS: Record<WatermarkMode, string> = {
  campaign: "Use the campaign watermark",
  custom: "Use my own image for this video",
  none: "No watermark",
};

/** Local preview URL of a chosen file; revoked when the file changes. */
export function useObjectUrl(file: File | null): string | null {
  const url = useMemo(
    () => (file && typeof URL.createObjectURL === "function" ? URL.createObjectURL(file) : null),
    [file],
  );
  useEffect(() => {
    return () => {
      if (url) URL.revokeObjectURL(url);
    };
  }, [url]);
  return url;
}

/**
 * Watermark choice for a video in a campaign (FR-CMP-06): the campaign's, its own image, or none.
 * `existingImageUrl` is the video's saved custom image, shown until a new file is chosen.
 */
export function WatermarkModeFields({
  idPrefix,
  mode,
  onModeChange,
  settings,
  onSettingsChange,
  file,
  onFileChange,
  existingImageUrl,
  existingFilename,
  disabled,
}: {
  idPrefix: string;
  mode: WatermarkMode;
  onModeChange: (m: WatermarkMode) => void;
  settings: WatermarkSettings;
  onSettingsChange: (s: WatermarkSettings) => void;
  file: File | null;
  onFileChange: (f: File | null) => void;
  existingImageUrl?: string | null;
  existingFilename?: string | null;
  disabled?: boolean;
}) {
  const localUrl = useObjectUrl(file);
  const err = mode === "custom" ? watermarkSettingsError(settings) : null;
  return (
    <div className="space-y-3">
      <div className="space-y-1.5">
        <Label htmlFor={`${idPrefix}-mode`}>Watermark</Label>
        <Select
          id={`${idPrefix}-mode`}
          value={mode}
          disabled={disabled}
          onChange={(e) => onModeChange(e.target.value as WatermarkMode)}
        >
          {(Object.keys(WATERMARK_MODE_LABELS) as WatermarkMode[]).map((m) => (
            <option key={m} value={m}>
              {WATERMARK_MODE_LABELS[m]}
            </option>
          ))}
        </Select>
      </div>
      {mode === "custom" && (
        <div className="flex flex-wrap gap-4">
          <WatermarkPreview imageUrl={localUrl ?? existingImageUrl} settings={settings} />
          <div className="min-w-0 flex-1 space-y-3" style={{ minWidth: "14rem" }}>
            <div className="space-y-1">
              <Label htmlFor={`${idPrefix}-file`}>Watermark image</Label>
              <Input
                id={`${idPrefix}-file`}
                type="file"
                accept=".png,.webp,.jpg,.jpeg"
                disabled={disabled}
                onChange={(e) => onFileChange(e.target.files?.[0] ?? null)}
              />
              <p className="text-muted-foreground text-xs">
                PNG, WEBP or JPG up to 5 MB. Transparent borders are trimmed automatically.
                {existingFilename && !file ? ` Current: ${existingFilename}.` : ""}
                {!file && !existingFilename ? " Without an image the video renders with no watermark." : ""}
              </p>
            </div>
            <WatermarkSettingsFields
              idPrefix={`${idPrefix}-wm`}
              value={settings}
              onChange={onSettingsChange}
              disabled={disabled}
            />
            {err && (
              <p role="alert" className="text-destructive text-sm">
                {err}
              </p>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
