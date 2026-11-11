"use client";

import { Input, Select } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { WATERMARK_POSITIONS, type WatermarkPosition, type WatermarkSettings } from "@/lib/campaigns";

/** Position, width, opacity and margin of a watermark (FR-CMP-05), shared by campaigns and videos. */
export function WatermarkSettingsFields({
  idPrefix,
  value,
  onChange,
  disabled,
}: {
  idPrefix: string;
  value: WatermarkSettings;
  onChange: (next: WatermarkSettings) => void;
  disabled?: boolean;
}) {
  const num = (raw: string, fallback: number) => {
    const n = Number(raw);
    return Number.isFinite(n) ? n : fallback;
  };
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      <div className="space-y-1">
        <Label htmlFor={`${idPrefix}-position`}>Position</Label>
        <Select
          id={`${idPrefix}-position`}
          value={value.position}
          disabled={disabled}
          onChange={(e) => onChange({ ...value, position: e.target.value as WatermarkPosition })}
        >
          {WATERMARK_POSITIONS.map((p) => (
            <option key={p.value} value={p.value}>
              {p.label}
            </option>
          ))}
        </Select>
      </div>
      <div className="space-y-1">
        <Label htmlFor={`${idPrefix}-width`}>Width (% of frame, 1 to 100)</Label>
        <Input
          id={`${idPrefix}-width`}
          type="number"
          min={1}
          max={100}
          step={1}
          value={value.width_pct}
          disabled={disabled}
          onChange={(e) => onChange({ ...value, width_pct: num(e.target.value, value.width_pct) })}
        />
      </div>
      <div className="space-y-1">
        <Label htmlFor={`${idPrefix}-opacity`}>Opacity ({Math.round(value.opacity * 100)}%)</Label>
        <input
          id={`${idPrefix}-opacity`}
          type="range"
          min={0.05}
          max={1}
          step={0.05}
          value={value.opacity}
          disabled={disabled}
          className="w-full"
          onChange={(e) => onChange({ ...value, opacity: num(e.target.value, value.opacity) })}
        />
      </div>
      <div className="space-y-1">
        <Label htmlFor={`${idPrefix}-margin`}>Margin (px of 1080 wide, 0 to 500)</Label>
        <Input
          id={`${idPrefix}-margin`}
          type="number"
          min={0}
          max={500}
          step={5}
          value={value.margin_px}
          disabled={disabled}
          onChange={(e) =>
            onChange({ ...value, margin_px: Math.round(num(e.target.value, value.margin_px)) })
          }
        />
      </div>
    </div>
  );
}

/** Whether the numbers are inside what the API accepts. */
export function watermarkSettingsError(s: WatermarkSettings): string | null {
  if (!(s.width_pct >= 1 && s.width_pct <= 100)) return "Width must be between 1 and 100 percent.";
  if (!(s.opacity >= 0.05 && s.opacity <= 1)) return "Opacity must be between 5 and 100 percent.";
  if (!(s.margin_px >= 0 && s.margin_px <= 500)) return "Margin must be between 0 and 500 pixels.";
  return null;
}
