/** Client-side file validation mirroring the backend whitelist and size cap; the backend stays the authority. */

import {
  ALLOWED_EXTENSIONS,
  ALLOWED_EXTENSIONS_LABEL,
  MAX_FILE_SIZE_BYTES,
  MAX_FILE_SIZE_LABEL,
  type AllowedExtension,
} from "@/lib/constants";

export type FileValidationResult =
  | { ok: true }
  | { ok: false; error: string; vars: Record<string, string | number> };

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
      error: "notifications.unsupportedFile",
      vars: { extension: ext, allowed: ALLOWED_EXTENSIONS_LABEL },
    };
  }
  if (file.size > MAX_FILE_SIZE_BYTES) {
    return {
      ok: false,
      error: "notifications.fileTooLarge",
      vars: { name: file.name, limit: MAX_FILE_SIZE_LABEL },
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
