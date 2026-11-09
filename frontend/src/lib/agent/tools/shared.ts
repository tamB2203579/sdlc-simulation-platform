
import { z } from "zod";

import { BackendError } from "../backend";

/** Readable failure for the model; tools return `{ error }` instead of throwing, which would abort the stream. */
export function describeError(error: unknown, fallback: string): string {
  if (error instanceof BackendError) return error.message || fallback;
  if (error instanceof Error && error.message) return error.message;
  return fallback;
}

/** Treat `""`/`null` as not provided; models fill unused optional fields with them. */
export const blankToUndefined = (value: unknown) =>
  value === null || (typeof value === "string" && value.trim() === "")
    ? undefined
    : value;

/** An optional field whose blank string / null input means "no filter". */
export function optionalText<T extends z.ZodType>(schema: T) {
  return z.preprocess(blankToUndefined, schema.optional());
}

/** An optional id/number field where `0`, `"0"`, `""` and `null` mean "none". */
export const blankIdToUndefined = (value: unknown) =>
  value === 0 || value === "0" ? undefined : blankToUndefined(value);

/** Integer clamped to `[min, max]`; models ignore bounds and a rejection costs the whole call. */
export function boundedInt(min: number, max: number, fallback: number) {
  return z.preprocess((value) => {
    const num = typeof value === "string" ? Number(value) : value;
    if (typeof num !== "number" || !Number.isFinite(num)) return undefined;
    return Math.min(max, Math.max(min, Math.trunc(num)));
  }, z.number().int().min(min).max(max).default(fallback));
}
