/** Build a user-facing message that says what failed and what to do next (NFR-U2). */
export function describeApiError(action: string, err: unknown): string {
  if (err instanceof ApiError) {
    return `${action} failed: ${err.message}`;
  }
  return `${action} failed: API unreachable. Run \`make up\` and check that the api container is running.`;
}

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status?: number,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export function httpError(status: number): ApiError {
  return new ApiError(
    `API returned HTTP ${status}. Check the api logs with \`make logs\` or \`docker compose logs api\`.`,
    status,
  );
}

type ValidationItem = { loc?: (string | number)[]; msg?: string };

export interface ParsedApiError {
  /** Message suitable for a toast or a general error line. */
  message: string;
  /** Field name (last `loc` segment) to message, for 422 validation errors. */
  fields: Record<string, string>;
}

/** Turn a FastAPI error body (string `detail` or 422 `detail` array) into messages. */
export function parseErrorBody(body: unknown): ParsedApiError {
  const detail = (body as { detail?: unknown } | null | undefined)?.detail;
  if (typeof detail === "string") return { message: detail, fields: {} };
  if (Array.isArray(detail)) {
    const fields: Record<string, string> = {};
    const parts: string[] = [];
    for (const item of detail as ValidationItem[]) {
      const msg = item.msg ?? "Invalid value";
      const name = item.loc?.filter((l) => l !== "body" && l !== "query").pop();
      if (typeof name === "string") fields[name] = msg;
      parts.push(typeof name === "string" ? `${name}: ${msg}` : msg);
    }
    return { message: parts.join("; ") || "Validation failed", fields };
  }
  return { message: "", fields: {} };
}

export class ApiRequestError extends ApiError {
  constructor(
    message: string,
    status: number,
    readonly fields: Record<string, string> = {},
  ) {
    super(message, status);
    this.name = "ApiRequestError";
  }
}

export function requestError(status: number, body: unknown): ApiError {
  const parsed = parseErrorBody(body);
  if (!parsed.message) return httpError(status);
  return new ApiRequestError(parsed.message, status, parsed.fields);
}
