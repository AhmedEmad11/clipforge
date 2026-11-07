import { describe, expect, it } from "vitest";

import { DEFAULT_API_URL, resolveApiBaseUrl } from "@/lib/api/config";

describe("resolveApiBaseUrl", () => {
  it("defaults to localhost:8000 when unset or blank", () => {
    expect(resolveApiBaseUrl(undefined)).toBe(DEFAULT_API_URL);
    expect(resolveApiBaseUrl("  ")).toBe("http://localhost:8000");
  });
  it("uses the env value and strips trailing slashes", () => {
    expect(resolveApiBaseUrl("http://api:8000//")).toBe("http://api:8000");
  });
});
