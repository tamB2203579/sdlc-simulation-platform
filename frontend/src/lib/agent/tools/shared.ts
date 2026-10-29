/** Helpers shared by the agent tools. */

import { z } from "zod";

import { BackendError } from "../backend";

/**
 * A readable failure string for the model to report honestly.
 *
 * Tools never throw: an exception would abort the whole stream. They return
 * `{ error }` instead, and the prompt requires the agent to say the lookup
 * failed rather than invent an answer.
 */
export function describeError(error: unknown, fallback: string): string {
  if (error instanceof BackendError) return error.message || fallback;
  if (error instanceof Error && error.message) return error.message;
  return fallback;
}

/**
 * Models routinely fill unused optional fields with `""` (or `null`) instead of
 * omitting them. Treat those as "not provided" so a stray empty string does not
 * fail schema validation and kill the tool call.
 */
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

/**
 * An integer bounded to `[min, max]`, clamped rather than rejected.
 *
 * Language models regularly ignore numeric bounds (asking for `limit: 50` on a
 * 20-max tool) and a rejection costs the whole call; clamping keeps the intent
 * and only trims the page size.
 */
export function boundedInt(min: number, max: number, fallback: number) {
  return z.preprocess((value) => {
    const num = typeof value === "string" ? Number(value) : value;
    if (typeof num !== "number" || !Number.isFinite(num)) return undefined;
    return Math.min(max, Math.max(min, Math.trunc(num)));
  }, z.number().int().min(min).max(max).default(fallback));
}
