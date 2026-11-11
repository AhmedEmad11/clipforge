import { watermarkPlacement, type WatermarkSettings } from "@/lib/campaigns";

/**
 * Sample 9:16 frame with the watermark where the renderer puts it (FR-CMP-05). The placeholder
 * caption and headline show that the watermark sits above them. Sizes are percentages, so the
 * preview matches the 1080x1920 render at any display size.
 */
export function WatermarkPreview({
  imageUrl,
  settings,
  className,
}: {
  imageUrl: string | null | undefined;
  settings: WatermarkSettings;
  className?: string;
}) {
  const p = watermarkPlacement(settings);
  return (
    <div
      role="img"
      aria-label="Preview of the watermark on a vertical video frame"
      data-testid="watermark-preview"
      className={`relative aspect-[9/16] w-44 shrink-0 overflow-hidden rounded-md bg-gradient-to-b from-slate-700 to-slate-900 ${className ?? ""}`}
    >
      <div className="absolute inset-x-[8%] top-[10%] rounded bg-white/15 px-2 py-1 text-center text-[9px] font-semibold text-white">
        Headline
      </div>
      <div className="absolute inset-x-[8%] bottom-[22%] rounded bg-yellow-300/90 px-2 py-1 text-center text-[10px] font-bold text-black">
        Captions
      </div>
      <div
        data-testid="watermark-preview-mark"
        className="absolute"
        style={{
          width: `${p.widthPct}%`,
          left: p.left,
          right: p.right,
          top: p.top,
          bottom: p.bottom,
          transform: p.transform,
          opacity: p.opacity,
        }}
      >
        {imageUrl ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={imageUrl} alt="" className="block w-full" />
        ) : (
          <div className="flex aspect-square w-full items-center justify-center rounded border border-dashed border-white text-[8px] text-white">
            logo
          </div>
        )}
      </div>
    </div>
  );
}
