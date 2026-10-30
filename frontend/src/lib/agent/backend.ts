/**
 * Server-side client for the Flask backend.
 *
 * The tools run in the Next server, so they need the same `{ success, data }`
 * unwrapping the browser client already has (`src/api/client.ts`), plus a
 * timeout: a hung backend must not hang an agent turn.
 */

import { API_BASE_URL } from "@/lib/constants";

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

/**
 * Call a backend endpoint and return its `data` payload.
 * Throws {@link BackendError} for network failures, non-2xx responses and
 * envelopes that report failure.
 */
export async function callBackend<T>(
  path: string,
  { method = "GET", json, timeoutMs = DEFAULT_TIMEOUT_MS }: CallBackendOptions = {},
): Promise<T> {
  const url = `${API_BASE_URL}${path.startsWith("/") ? path : `/${path}`}`;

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
