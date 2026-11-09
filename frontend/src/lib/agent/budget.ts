/** Keeps tool results within the context budget by shortening the biggest lists; marks them `truncated: true`. */

/** Character length of the compact JSON encoding of `value`. */
export function jsonLength(value: unknown): number {
  return JSON.stringify(value)?.length ?? 0;
}

function longestArray(root: unknown): { items: unknown[] } | null {
  const best: { items: unknown[] } = { items: [] };

  const walk = (node: unknown, depth: number) => {
    if (depth > 6 || node === null || typeof node !== "object") return;
    if (Array.isArray(node)) {
      if (node.length > best.items.length) best.items = node;
      for (const item of node) walk(item, depth + 1);
      return;
    }
    for (const value of Object.values(node as Record<string, unknown>)) {
      walk(value, depth + 1);
    }
  };

  walk(root, 0);
  return best.items.length > 0 ? best : null;
}

/** Return `value` if it fits, else halve its longest arrays until it does (max 60 passes). */
export function fitToBudget<T>(value: T, maxChars: number): T {
  if (jsonLength(value) <= maxChars) return value;

  const clone = structuredClone(value) as unknown;

  for (let pass = 0; pass < 60; pass += 1) {
    if (jsonLength(clone) <= maxChars) break;
    const longest = longestArray(clone);
    if (!longest || longest.items.length <= 1) break;
    longest.items.splice(Math.ceil(longest.items.length / 2));
  }

  if (clone && typeof clone === "object" && !Array.isArray(clone)) {
    (clone as Record<string, unknown>).truncated = true;
  }

  return clone as T;
}

/** Empty top-level arrays in `fields` order until the payload fits; for when some lists matter more. */
export function trimFieldsToBudget<T extends Record<string, unknown>>(
  value: T,
  fields: readonly string[],
  maxChars: number,
): T & { truncated?: boolean } {
  if (jsonLength(value) <= maxChars) return value;

  const clone = structuredClone(value) as T & Record<string, unknown>;

  for (const field of fields) {
    const list = clone[field];
    if (!Array.isArray(list)) continue;
    while (list.length > 0 && jsonLength(clone) > maxChars) list.pop();
  }

  (clone as Record<string, unknown>).truncated = true;
  return clone;
}

/** Trim a free-text field to `maxChars`, marking the cut with an ellipsis. */
export function truncateText(text: string, maxChars: number): string {
  return text.length <= maxChars ? text : `${text.slice(0, maxChars - 1)}…`;
}
