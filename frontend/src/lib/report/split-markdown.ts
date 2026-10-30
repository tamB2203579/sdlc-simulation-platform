/**
 * Split a compiled SRS into one chunk per chapter.
 *
 * A 58 KB document re-parsed by `react-markdown` on every stream update is too
 * expensive. Chapters are stable once written, so each becomes a memoized
 * component and only the chapter that is still growing re-renders.
 */

import type { ReportSection } from "@/api/report";

export interface MarkdownChunk {
  /** Stable React key: the chapter anchor, or `__intro` for the preamble. */
  key: string;
  anchor: string | null;
  title: string | null;
  markdown: string;
}

const CHAPTER_LINE = /^##\s+(.+?)\s*#*\s*$/;

/**
 * Chapters are located by heading text (the anchors in `sections` are derived
 * from the same headings). When the markdown no longer matches the outline —
 * mid-edit, say — the whole document is returned as a single chunk.
 */
export function splitBySections(
  markdown: string,
  sections: ReportSection[],
): MarkdownChunk[] {
  if (!markdown) return [];
  if (sections.length === 0) {
    return [{ key: "__all", anchor: null, title: null, markdown }];
  }

  const starts: { index: number; anchor: string; title: string }[] = [];
  let offset = 0;
  let expected = 0;

  for (const line of markdown.split("\n")) {
    const match = CHAPTER_LINE.exec(line);
    if (match && expected < sections.length) {
      const wanted = sections[expected].title.trim();
      const found = match[1].trim();
      if (found === wanted) {
        starts.push({ index: offset, anchor: sections[expected].anchor, title: found });
        expected += 1;
      }
    }
    offset += line.length + 1;
  }

  if (starts.length === 0) {
    return [{ key: "__all", anchor: null, title: null, markdown }];
  }

  const chunks: MarkdownChunk[] = [];
  const preamble = markdown.slice(0, starts[0].index);
  if (preamble.trim()) {
    chunks.push({ key: "__intro", anchor: null, title: null, markdown: preamble });
  }

  starts.forEach((start, index) => {
    const end = index + 1 < starts.length ? starts[index + 1].index : markdown.length;
    chunks.push({
      key: start.anchor,
      anchor: start.anchor,
      title: start.title,
      markdown: markdown.slice(start.index, end),
    });
  });

  return chunks;
}
