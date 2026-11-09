/** Server-side Flask client with envelope unwrapping and a timeout so a hung backend cannot hang a turn. */

/** A backend call that failed or returned no data. */
export class BackendError extends Error {
  readonly status: number;
  readonly details?: unknown;

  constructor(message: string, status: number, details?: unknown) {
    super(message);
    this.name = "BackendError";
    this.status = status;
    this.details = details;
  }
}

interface BackendEnvelope<T> {
  success: boolean;
  data?: T;
  error?: string;
}

interface CallBackendOptions {
  method?: "GET" | "POST" | "PUT" | "DELETE";
  json?: unknown;
  timeoutMs?: number;
}

const DEFAULT_TIMEOUT_MS = 15_000;

/** Return a backend endpoint's `data`; throws {@link BackendError} on any failure. */
export async function callBackend<T>(
  path: string,
  { method = "GET", json, timeoutMs = DEFAULT_TIMEOUT_MS }: CallBackendOptions = {},
): Promise<T> {
  const baseUrl = process.env.BACKEND_INTERNAL_URL?.trim().replace(/\/$/, "") || "http://localhost:5000";
  const url = `${baseUrl}${path.startsWith("/") ? path : `/${path}`}`;

  let response: Response;
  try {
    response = await fetch(url, {
      method,
      headers: json === undefined ? undefined : { "Content-Type": "application/json" },
      body: json === undefined ? undefined : JSON.stringify(json),
      cache: "no-store",
      signal: AbortSignal.timeout(timeoutMs),
    });
  } catch (cause) {
    if (cause instanceof Error && cause.name === "TimeoutError") {
      throw new BackendError(`The backend did not respond within ${timeoutMs / 1000} s`, 0, cause);
    }
    throw new BackendError("The backend is unreachable", 0, cause);
  }

  const payload = (await response.json().catch(() => null)) as BackendEnvelope<T> | null;

  if (!response.ok || !payload?.success) {
    throw new BackendError(
      payload?.error || `Backend request failed (${response.status})`,
      response.status,
      payload,
    );
  }
  if (payload.data === undefined) {
    throw new BackendError("The backend returned no data", response.status, payload);
  }

  return payload.data;
}
