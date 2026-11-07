import { describe, expect, it } from "vitest";

import { formatBytes, formatDuration, formatPercent, formatResolution, formatSpeed } from "@/lib/format";

describe("formatters", () => {
  it("formats duration as h:mm:ss", () => {
    expect(formatDuration(0)).toBe("0:00:00");
    expect(formatDuration(65.4)).toBe("0:01:05");
    expect(formatDuration(3725)).toBe("1:02:05");
    expect(formatDuration(null)).toBe("—");
  });
  it("formats sizes", () => {
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(1536)).toBe("1.5 KB");
    expect(formatBytes(5 * 1024 ** 2)).toBe("5.0 MB");
    expect(formatBytes(10 * 1024 ** 3)).toBe("10.0 GB");
    expect(formatBytes(null)).toBe("—");
  });
  it("formats speed, resolution and percent", () => {
    expect(formatSpeed(2 * 1024 ** 2)).toBe("2.0 MB/s");
    expect(formatSpeed(0)).toBe("—");
    expect(formatResolution(1920, 1080)).toBe("1920×1080");
    expect(formatResolution(null, null)).toBe("—");
    expect(formatPercent(0.456)).toBe("46%");
  });
});
