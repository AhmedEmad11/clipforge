"use client";

import { useEffect, useState } from "react";

import { alphaBBox, watermarkPlacement, type TrimBox, type WatermarkSettings } from "@/lib/campaigns";

interface Measured {
  url: string;
  naturalW: number;
  naturalH: number;
  box: TrimBox | null; // null: nothing to trim (or the image could not be read)
}

/** Visible region of the image: transparent borders are trimmed like the renderer does. */
function useTrim(url: string | null | undefined): Measured | null {
  const [measured, setMeasured] = useState<Measured | null>(null);
  useEffect(() => {
    if (!url) return;
    let cancelled = false;
    const img = new Image();
    img.crossOrigin = "anonymous";
    img.onload = () => {
      if (cancelled) return;
      const { naturalWidth: w, naturalHeight: h } = img;
      let box: TrimBox | null = null;
      try {
        const canvas = document.createElement("canvas");
        canvas.width = w;
        canvas.height = h;
        const ctx = canvas.getContext("2d");
        if (ctx) {
          ctx.drawImage(img, 0, 0);
          const found = alphaBBox(ctx.getImageData(0, 0, w, h));
          if (found && !(found.x === 0 && found.y === 0 && found.w === w && found.h === h)) box = found;
        }
      } catch {
        box = null; // the browser would not let us read the pixels: show the whole image
      }
      setMeasured({ url, naturalW: w, naturalH: h, box });
    };
    img.src = url;
    return () => {
      cancelled = true;
    };
  }, [url]);
  return measured && measured.url === url ? measured : null;
}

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
  const trim = useTrim(imageUrl);
  const box = trim?.box ?? null;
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
          box && trim ? (
            <div
              data-testid="watermark-preview-trim"
              className="relative w-full overflow-hidden"
              style={{ aspectRatio: `${box.w} / ${box.h}` }}
            >
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src={imageUrl}
                alt=""
                className="absolute max-w-none"
                style={{
                  width: `${(trim.naturalW / box.w) * 100}%`,
                  left: `${(-box.x / box.w) * 100}%`,
                  top: `${(-box.y / box.h) * 100}%`,
                }}
              />
            </div>
          ) : (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={imageUrl} alt="" className="block w-full" />
          )
        ) : (
          <div className="flex aspect-square w-full items-center justify-center rounded border border-dashed border-white text-[8px] text-white">
            logo
          </div>
        )}
      </div>
    </div>
  );
}
