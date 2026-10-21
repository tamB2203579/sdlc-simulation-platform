/**
 * Thin typed fetch wrapper around the backend REST API.
 * Every endpoint module (api/projects.ts, ...) goes through `apiFetch` so that
 * base URL, JSON parsing, and error handling live in exactly one place.
 */

import { API_BASE_URL } from "@/lib/constants";

/** Normalized API error carrying the HTTP status and any server message. */
export class ApiError extends Error {
  readonly status: number;
  readonly details?: unknown;

  constructor(message: string, status: number, details?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.details = details;
  }
}

type ApiFetchOptions = Omit<RequestInit, "body"> & {
  /** JSON body — serialized automatically. Mutually exclusive with formData. */
  json?: unknown;
  /** Multipart body (file uploads). Mutually exclusive with json. */
  formData?: FormData;
};

/**
 * Perform a request against the backend and parse the JSON response.
 * Throws {@link ApiError} on non-2xx responses or network failures.
 */
export async function apiFetch<T>(
  path: string,
  { json, formData, headers, ...init }: ApiFetchOptions = {},
): Promise<T> {
  const url = `${API_BASE_URL}${path.startsWith("/") ? path : `/${path}`}`;

  const finalHeaders = new Headers(headers);
  let body: BodyInit | undefined;

  if (formData) {
    body = formData; // browser sets the multipart boundary automatically
  } else if (json !== undefined) {
    finalHeaders.set("Content-Type", "application/json");
    body = JSON.stringify(json);
  }

  let response: Response;
  try {
    response = await fetch(url, { ...init, headers: finalHeaders, body });
  } catch (cause) {
    throw new ApiError(
      "Network error — could not reach the server.",
      0,
      cause,
    );
  }

  const payload = await parseBody(response);

  if (!response.ok) {
    const message =
      (isRecord(payload) && typeof payload.error === "string" && payload.error) ||
      (isRecord(payload) && typeof payload.message === "string" && payload.message) ||
      `Request failed with status ${response.status}`;
    throw new ApiError(message, response.status, payload);
  }

  return payload as T;
}

/** Backend { success, data } response envelope. */
interface ApiEnvelope<T> {
  success: boolean;
  data?: T;
  error?: string;
}

/**
 * Like {@link apiFetch}, but unwraps the backend's { success, data } envelope.
 * Throws {@link ApiError} when the envelope reports failure or carries no data.
 */
export async function apiData<T>(
  path: string,
  options: ApiFetchOptions = {},
): Promise<T> {
  const envelope = await apiFetch<ApiEnvelope<T>>(path, options);
  if (!envelope.success || envelope.data === undefined) {
    throw new ApiError(envelope.error || "Request failed", 0, envelope);
  }
  return envelope.data;
}

async function parseBody(response: Response): Promise<unknown> {
  const contentType = response.headers.get("content-type") ?? "";
  if (contentType.includes("application/json")) {
    return response.json().catch(() => null);
  }
  const text = await response.text().catch(() => "");
  return text || null;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}
