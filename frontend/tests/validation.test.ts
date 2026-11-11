import { describe, expect, it } from "vitest";

import { parseErrorBody } from "@/lib/api/errors";
import { validateAddVideo, validateFile, validateNote, validateUrl } from "@/lib/validation";

describe("validation", () => {
  it("requires a permission note", () => {
    const e = validateAddVideo({ mode: "url", file: null, url: "https://a.com/x.mp4", note: "   " });
    expect(e.note).toMatch(/required/);
    expect(e.url).toBeUndefined();
  });
  it("accepts only http(s) URLs", () => {
    expect(validateUrl("https://a.com/x.mp4")).toBeNull();
    expect(validateUrl("http://a.com/x.mp4")).toBeNull();
    expect(validateUrl("ftp://a.com/x.mp4")).toMatch(/http/);
    expect(validateUrl("not a url")).toMatch(/valid URL/);
    expect(validateUrl("")).toMatch(/Enter/);
  });
  it("checks file extension and size", () => {
    expect(validateFile({ name: "a.MP4", size: 5 })).toBeNull();
    expect(validateFile({ name: "a.avi", size: 5 })).toMatch(/Unsupported/);
    expect(validateFile({ name: "a.mp4", size: 11 * 1024 ** 3 })).toMatch(/10 GB/);
    expect(validateFile(null)).toMatch(/Choose/);
  });
  it("parses FastAPI errors", () => {
    expect(parseErrorBody({ detail: "Nope" })).toEqual({ message: "Nope", fields: {} });
    const p = parseErrorBody({
      detail: [{ loc: ["body", "url"], msg: "Private URLs are blocked", type: "x" }],
    });
    expect(p.fields.url).toBe("Private URLs are blocked");
    expect(p.message).toContain("url");
  });
});

describe("validateNote with a campaign", () => {
  it("allows an empty note only when a campaign is picked", () => {
    expect(validateNote("  ")).toBe("Permission note is required.");
    expect(validateNote("  ", true)).toBeNull();
    expect(validateNote("x".repeat(501), true)).toMatch(/at most/);
  });
});
