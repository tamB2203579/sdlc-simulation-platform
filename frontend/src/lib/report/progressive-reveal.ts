/**
 * Where to cut a growing document so it can be revealed a little at a time.
 *
 * The compiler hands over whole chapters; the preview shows them flowing in.
 * A cut never splits a word, and tables and headings appear as whole blocks
 * because a half-written row or heading renders as broken markdown.
 */

/** Steady reveal speed, in characters per second. */
const BASE_CHARS_PER_SECOND = 600;
/** Longest a backlog may take to clear, so the text never falls far behind the poll. */
const CATCH_UP_MS = 2_000;

const TABLE_OR_HEADING = /^[ \t]*(\||#)/;

function lineStartAt(text: string, index: number): number {
  return text.lastIndexOf("\n", index - 1) + 1;
}

function lineEndAt(text: string, index: number): number {
  const end = text.indexOf("\n", index);
  return end === -1 ? text.length : end;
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
  if (TABLE_OR_HEADING.test(target.slice(start, start + 16))) {
    cut = lineEndAt(target, cut);
    // A table renders only once its header and separator rows exist: show it whole.
    if (/^[ \t]*\|/.test(target.slice(start, start + 16))) {
      while (cut < target.length && /^[ \t]*\|/.test(target.slice(cut + 1, cut + 17))) {
        cut = lineEndAt(target, cut + 1);
      }
    }
  }
  return cut;
}
