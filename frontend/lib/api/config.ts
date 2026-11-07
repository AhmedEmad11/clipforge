export const DEFAULT_API_URL = "http://localhost:8000";

/** Resolve the API base URL: trims whitespace and trailing slashes, falls back to the default. */
export function resolveApiBaseUrl(value: string | undefined | null): string {
  const trimmed = value?.trim().replace(/\/+$/, "");
  return trimmed ? trimmed : DEFAULT_API_URL;
}

// Must reference process.env.NEXT_PUBLIC_API_URL literally so Next.js inlines it at build time.
export const API_BASE_URL = resolveApiBaseUrl(process.env.NEXT_PUBLIC_API_URL);
