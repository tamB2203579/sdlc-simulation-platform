"use client";

/**
 * Minimal, safe markdown renderer for agent messages.
 *
 * The report agent answers in markdown (bullets, bold anchors, fenced drafts),
 * so raw text would show `**` and `-` markers. `react-markdown` escapes HTML by
 * default — no `rehype-raw` — so tool output can never inject markup. Styling
 * is applied from the wrapper with descendant variants, which keeps the
 * component free of per-tag overrides that would be re-created on every token.
 */

import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";

import type { MarkdownTextProps } from "@/components/step4/types";
import { cn } from "@/lib/utils";

const MARKDOWN_STYLES = [
  "min-w-0 space-y-2 break-words leading-relaxed",
  "[&>*:first-child]:mt-0 [&>*:last-child]:mb-0",
  "[&_p]:whitespace-pre-wrap",
  "[&_ul]:list-disc [&_ul]:space-y-1 [&_ul]:pl-5",
  "[&_ol]:list-decimal [&_ol]:space-y-1 [&_ol]:pl-5",
  "[&_li]:leading-relaxed",
  "[&_strong]:font-semibold [&_em]:italic",
  "[&_a]:underline [&_a]:underline-offset-2",
  "[&_h1]:font-heading [&_h1]:text-base [&_h1]:font-semibold",
  "[&_h2]:font-heading [&_h2]:text-sm [&_h2]:font-semibold",
  "[&_h3]:font-heading [&_h3]:text-sm [&_h3]:font-semibold",
  "[&_blockquote]:border-l-2 [&_blockquote]:border-border [&_blockquote]:pl-3 [&_blockquote]:text-muted-foreground",
  "[&_pre]:overflow-x-auto [&_pre]:rounded-lg [&_pre]:border [&_pre]:border-border/70 [&_pre]:bg-background/80 [&_pre]:p-3 [&_pre]:text-xs",
  "[&_pre_code]:bg-transparent [&_pre_code]:p-0",
  "[&_code]:rounded [&_code]:bg-background/80 [&_code]:px-1 [&_code]:py-0.5 [&_code]:font-mono [&_code]:text-[0.85em]",
  "[&_table]:w-full [&_table]:border-collapse [&_table]:text-xs",
  "[&_th]:border [&_th]:border-border/70 [&_th]:px-2 [&_th]:py-1 [&_th]:text-left [&_th]:font-semibold",
  "[&_td]:border [&_td]:border-border/70 [&_td]:px-2 [&_td]:py-1 [&_td]:align-top",
  "[&_hr]:border-border/70",
].join(" ");

export function MarkdownText({ text, className }: MarkdownTextProps) {
  return (
    <div className={cn(MARKDOWN_STYLES, className)}>
      <Markdown remarkPlugins={[remarkGfm]}>{text}</Markdown>
    </div>
  );
}
