/**
 * Find where a passage selected in the rendered preview lives in the markdown.
 *
 * `window.getSelection().toString()` returns rendered text: no `**`, no `#`,
 * no list markers, collapsed whitespace. A rewrite has to replace the source,
 * so this maps the rendered text back to a `[start, end)` range of the
 * markdown by comparing both sides with the markup stripped.
 */

export interface PassageRange {
  start: number;
  end: number;
}

/** Markup a line may start with: indentation, headings, quotes, list markers. */
const LINE_PREFIX = /^[ \t]*(?:#{1,6}[ \t]+|>[ \t]?|[-*+][ \t]+|\d+[.)][ \t]+)*/;
/** Inline markup that never shows up in rendered text. */
const INLINE_MARKUP = /[*_`|]/;

/**
 * The markdown with its markup stripped, and where every kept character came from. Built in one
 * linear pass and kept for the last document seen, since every proposal card asks about the same one.
 */
let projected: { markdown: string; plain: string; origin: number[] } | null = null;

function project(markdown: string) {
  if (projected?.markdown === markdown) return projected;
  const chars: string[] = [];
  const origin: number[] = [];
  let lineStart = true;
  // Tracked instead of asking the growing string, which made the pass quadratic.
  let lastSpace = true;
  const pushSpace = (at: number) => {
    if (!lastSpace) {
      chars.push(" ");
      origin.push(at);
      lastSpace = true;
    }
  };

  for (let i = 0; i < markdown.length; i += 1) {
    const ch = markdown[i];
    if (ch === "\n") {
      lineStart = true;
      pushSpace(i);
      continue;
    }
    if (lineStart) {
      lineStart = false;
      const prefix = LINE_PREFIX.exec(markdown.slice(i, i + 64))?.[0] ?? "";
      if (prefix) {
        i += prefix.length - 1;
        continue;
      }
    }
    if (INLINE_MARKUP.test(ch)) continue;
    if (/\s/.test(ch)) {
      pushSpace(i);
      continue;
    }
    chars.push(ch);
    origin.push(i);
    lastSpace = false;
  }
  projected = { markdown, plain: chars.join(""), origin };
  return projected;
}

export function locatePassage(markdown: string, passage: string): PassageRange | null {
  if (!passage.trim()) return null;

  const exact = markdown.indexOf(passage);
  if (exact >= 0) return { start: exact, end: exact + passage.length };

  const { plain, origin } = project(markdown);
  const needle = passage.replace(/[*_`|]/g, "").replace(/\s+/g, " ").trim();
  const at = needle ? plain.indexOf(needle) : -1;
  if (at < 0) return null;

  return { start: origin[at], end: origin[at + needle.length - 1] + 1 };
}
