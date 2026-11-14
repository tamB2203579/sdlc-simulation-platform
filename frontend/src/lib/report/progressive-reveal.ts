/** Where to cut a growing document for gradual reveal, never mid-word, table row or heading. */

/** Steady reveal speed, in characters per second: close to a model streaming its answer. */
const BASE_CHARS_PER_SECOND = 400;
/** Longest a backlog may take to clear: long enough to read as writing, short enough to keep up. */
const CATCH_UP_MS = 8_000;

const HEADING = /^[ \t]*#/;
const TABLE_ROW = /^[ \t]*\|/;

function lineStartAt(text: string, index: number): number {
  return text.lastIndexOf("\n", index - 1) + 1;
}

function lineEndAt(text: string, index: number): number {
  const end = text.indexOf("\n", index);
  return end === -1 ? text.length : end;
}

function lineAt(text: string, start: number): string {
  return text.slice(start, lineEndAt(text, start));
}

/** Characters to reveal in one tick of `tickMs`, given how much is still hidden. */
export function revealBudget(backlog: number, tickMs: number): number {
  const steady = (BASE_CHARS_PER_SECOND * tickMs) / 1000;
  const catchUp = (backlog * tickMs) / CATCH_UP_MS;
  return Math.max(1, Math.ceil(Math.max(steady, catchUp)));
}

/** End of the next slice of `target` to show after `from`, at most `target.length`. */
export function nextRevealCut(target: string, from: number, budget: number): number {
  if (from >= target.length) return target.length;

  let cut = Math.min(target.length, from + Math.max(1, Math.floor(budget)));
  while (cut < target.length && !/\s/.test(target[cut])) cut += 1;

  const start = lineStartAt(target, cut);
  const line = lineAt(target, start);
  if (HEADING.test(line)) return lineEndAt(target, cut);
  if (!TABLE_ROW.test(line)) return cut;

  // A table renders only once its header and separator rows exist; after that it grows row by row.
  let tableStart = start;
  while (tableStart > 0 && TABLE_ROW.test(lineAt(target, lineStartAt(target, tableStart - 1)))) {
    tableStart = lineStartAt(target, tableStart - 1);
  }
  const headerEnd = lineEndAt(target, tableStart);
  const separatorEnd = headerEnd < target.length ? lineEndAt(target, headerEnd + 1) : headerEnd;
  return Math.max(lineEndAt(target, cut), separatorEnd);
}
