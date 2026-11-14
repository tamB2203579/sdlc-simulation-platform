/** Split the SRS per chapter so only the growing chapter re-renders. */

import type { ReportSection } from "@/api/report";

export interface MarkdownChunk {
  /** Stable React key: the chapter anchor, or `__intro` for the preamble. */
  key: string;
  anchor: string | null;
  title: string | null;
  markdown: string;
}

const CHAPTER_LINE = /^##\s+(.+?)\s*#*\s*$/;

/** Locate chapters by heading text; if the markdown no longer matches the outline, return one chunk. */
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

const FENCE_LINE = /^\s*(```|~~~)/;

/** Blank-line separated blocks (paragraphs, lists, tables), never splitting a code fence. */
export function splitBlocks(markdown: string): string[] {
  const blocks: string[] = [];
  let current: string[] = [];
  let inFence = false;
  for (const line of markdown.split("\n")) {
    if (FENCE_LINE.test(line)) inFence = !inFence;
    if (!inFence && line.trim() === "") {
      if (current.length > 0) blocks.push(current.join("\n"));
      current = [];
    } else {
      current.push(line);
    }
  }
  if (current.length > 0) blocks.push(current.join("\n"));
  return blocks;
}

/** Close a bold or inline-code marker the reveal cut in half, so it never flashes as raw `**`. */
export function closeOpenMarkers(block: string): string {
  if (block.split("\n").filter((line) => FENCE_LINE.test(line)).length % 2 === 1) return block;
  let closed = block;
  if ((closed.match(/\*\*/g) ?? []).length % 2 === 1) closed += "**";
  if ((closed.replace(/\*\*/g, "").match(/`/g) ?? []).length % 2 === 1) closed += "`";
  return closed;
}
