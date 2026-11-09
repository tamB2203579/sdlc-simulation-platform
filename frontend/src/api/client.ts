/** Typed fetch wrapper: base URL, JSON parsing and error handling for every endpoint module. */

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

/** Request the backend and parse JSON; throws {@link ApiError} on non-2xx or network failure. */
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

interface ApiEnvelope<T> {
  success: boolean;
  data?: T;
  error?: string;
}

/** Like {@link apiFetch}, but unwraps the { success, data } envelope; throws {@link ApiError} on failure. */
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
