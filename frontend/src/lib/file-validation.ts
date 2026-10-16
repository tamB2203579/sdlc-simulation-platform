/**
 * Client-side file validation. Mirrors the backend whitelist + size cap so
 * users get instant feedback; the backend remains the authority. Reused by the
 * TS-04 dropzone and anywhere else files are accepted — do not reimplement.
 */

import {
  ALLOWED_EXTENSIONS,
  MAX_FILE_SIZE_BYTES,
  MAX_FILE_SIZE_LABEL,
  type AllowedExtension,
} from "@/lib/constants";

export interface FileValidationResult {
  ok: boolean;
  /** Human-readable reason when `ok` is false. */
  error?: string;
}

/** Lowercased extension without the dot, or "" if none. */
export function getExtension(fileName: string): string {
  const dot = fileName.lastIndexOf(".");
  return dot === -1 ? "" : fileName.slice(dot + 1).toLowerCase();
}

function isAllowedExtension(ext: string): ext is AllowedExtension {
  return (ALLOWED_EXTENSIONS as readonly string[]).includes(ext);
}

/** Validate a single file against the allowed types and size cap. */
export function validateFile(file: File): FileValidationResult {
  const ext = getExtension(file.name);
  if (!isAllowedExtension(ext)) {
    return {
      ok: false,
      error: `Unsupported file type ".${ext || "unknown"}". Allowed: ${ALLOWED_EXTENSIONS.map(
        (e) => `.${e}`,
      ).join(", ")}.`,
    };
  }
  if (file.size > MAX_FILE_SIZE_BYTES) {
    return {
      ok: false,
      error: `"${file.name}" exceeds the ${MAX_FILE_SIZE_LABEL} limit.`,
    };
  }
  return { ok: true };
}

/** Format a byte count as a short human-readable string (e.g. "2.4 MB"). */
export function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  const units = ["KB", "MB", "GB"];
  let value = bytes / 1024;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${value.toFixed(value < 10 ? 1 : 0)} ${units[unit]}`;
}
