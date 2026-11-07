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
