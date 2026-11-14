"use client";

/** SRS preview: outline anchor ids on headings and clickable `[FR-001]` badges; no raw HTML. */

import { memo, type ReactNode } from "react";
import Markdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";

import type { ReportSection } from "@/api/report";
import type { MdNode, SrsMarkdownProps } from "@/components/step4/types";
import { REQ_ID_PATTERN } from "@/lib/report/review";
import { closeOpenMarkers, splitBlocks } from "@/lib/report/split-markdown";
import { cn } from "@/lib/utils";


function badgeNode(id: string): MdNode {
  return {
    type: "srsBadge",
    data: {
      hName: "span",
      hProperties: { "data-req-id": id, className: "srs-badge" },
    },
    children: [{ type: "text", value: `[${id}]` }],
  };
}

function splitText(value: string): MdNode[] {
  const parts: MdNode[] = [];
  const pattern = new RegExp(REQ_ID_PATTERN.source, "g");
  let last = 0;
  let match: RegExpExecArray | null;

  while ((match = pattern.exec(value)) !== null) {
    if (match.index > last) {
      parts.push({ type: "text", value: value.slice(last, match.index) });
    }
    parts.push(badgeNode(match[1]));
    last = pattern.lastIndex;
  }
  if (last < value.length) parts.push({ type: "text", value: value.slice(last) });
  return parts.length > 0 ? parts : [{ type: "text", value }];
}

function walk(node: MdNode): void {
  if (!node.children) return;
  const next: MdNode[] = [];
  for (const child of node.children) {
    if (child.type === "text" && typeof child.value === "string" && new RegExp(REQ_ID_PATTERN.source).test(child.value)) {
      next.push(...splitText(child.value));
    } else {
      walk(child);
      next.push(child);
    }
  }
  node.children = next;
}

/** Remark plugin: turn a `[FR-001]`-style id into a `span[data-req-id]`. */
function remarkReqBadges(): (tree: unknown) => void {
  return (tree) => walk(tree as MdNode);
}

/** Text content of a heading's children, for anchor lookups. */
function textOf(children: ReactNode): string {
  if (typeof children === "string" || typeof children === "number") return String(children);
  if (Array.isArray(children)) return children.map(textOf).join("");
  if (children && typeof children === "object" && "props" in children) {
    return textOf((children as { props?: { children?: ReactNode } }).props?.children);
  }
  return "";
}

function slugify(title: string): string {
  return (
    title
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-|-$/g, "") || "section"
  );
}

function anchorMap(sections: ReportSection[]): Map<string, string> {
  const map = new Map<string, string>();
  for (const section of sections) {
    map.set(section.title, section.anchor);
    for (const child of section.children ?? []) map.set(child.title, child.anchor);
  }
  return map;
}

export const SRS_MARKDOWN_STYLES = [
  "min-w-0 break-words text-sm leading-relaxed",
  "[&>*:first-child]:mt-0 [&>*:last-child]:mb-0",
  "[&_h1]:mb-3 [&_h1]:mt-6 [&_h1]:font-heading [&_h1]:text-xl [&_h1]:font-semibold [&_h1]:tracking-tight",
  "[&_h2]:mb-2 [&_h2]:mt-8 [&_h2]:scroll-mt-4 [&_h2]:border-b [&_h2]:border-border/70 [&_h2]:pb-1.5 [&_h2]:font-heading [&_h2]:text-base [&_h2]:font-semibold",
  "[&_h3]:mb-1.5 [&_h3]:mt-5 [&_h3]:scroll-mt-4 [&_h3]:font-heading [&_h3]:text-sm [&_h3]:font-semibold",
  "[&_h4]:mb-1 [&_h4]:mt-4 [&_h4]:scroll-mt-4 [&_h4]:text-sm [&_h4]:font-semibold",
  "[&_p]:my-2",
  "[&_ul]:my-2 [&_ul]:list-disc [&_ul]:space-y-1 [&_ul]:pl-5",
  "[&_ol]:my-2 [&_ol]:list-decimal [&_ol]:space-y-1 [&_ol]:pl-5",
  "[&_li]:leading-relaxed",
  "[&_strong]:font-semibold [&_em]:italic",
  "[&_a]:underline [&_a]:underline-offset-2",
  "[&_blockquote]:my-3 [&_blockquote]:border-l-2 [&_blockquote]:border-border [&_blockquote]:pl-3 [&_blockquote]:text-muted-foreground",
  "[&_pre]:my-3 [&_pre]:overflow-x-auto [&_pre]:rounded-lg [&_pre]:border [&_pre]:border-border/70 [&_pre]:bg-background/80 [&_pre]:p-3 [&_pre]:text-xs",
  "[&_pre_code]:bg-transparent [&_pre_code]:p-0",
  "[&_code]:rounded [&_code]:bg-background/80 [&_code]:px-1 [&_code]:py-0.5 [&_code]:font-mono [&_code]:text-[0.85em]",
  "[&_table]:my-3 [&_table]:w-full [&_table]:border-collapse [&_table]:text-xs",
  "[&_th]:border [&_th]:border-border/70 [&_th]:bg-muted/40 [&_th]:px-2 [&_th]:py-1 [&_th]:text-left [&_th]:font-semibold",
  "[&_td]:border [&_td]:border-border/70 [&_td]:px-2 [&_td]:py-1 [&_td]:align-top",
  "[&_hr]:my-5 [&_hr]:border-border/70",
].join(" ");

/** The rendered markdown without the styled container, so blocks of one chapter can share it. */
const MarkdownBody = memo(function MarkdownBody({
  markdown,
  sections,
  activeReqId,
  onReqClick,
}: Omit<SrsMarkdownProps, "className">) {
  const anchors = anchorMap(sections);

  const components: Components = {
    h1: ({ children }) => (
      <h1 id={anchors.get(textOf(children)) ?? slugify(textOf(children))}>{children}</h1>
    ),
    h2: ({ children }) => (
      <h2 id={anchors.get(textOf(children)) ?? slugify(textOf(children))}>{children}</h2>
    ),
    h3: ({ children }) => (
      <h3 id={anchors.get(textOf(children)) ?? slugify(textOf(children))}>{children}</h3>
    ),
    h4: ({ children }) => (
      <h4 id={anchors.get(textOf(children)) ?? slugify(textOf(children))}>{children}</h4>
    ),
    span: ({ children, ...props }) => {
      const reqId = (props as Record<string, unknown>)["data-req-id"];
      if (typeof reqId === "string") {
        return (
          <button
            type="button"
            data-req-id={reqId}
            onClick={() => onReqClick?.(reqId)}
            className={cn(
              "mx-0.5 inline-flex cursor-pointer items-center rounded-md bg-primary/10 px-1.5 py-0.5 font-mono text-[0.78em] font-semibold text-primary ring-1 ring-primary/20 transition-colors hover:bg-primary/20",
              activeReqId === reqId && "bg-primary/25 ring-2 ring-primary",
            )}
            title={reqId}
          >
            {children}
          </button>
        );
      }
      return <span>{children}</span>;
    },
  };

  return (
    <Markdown remarkPlugins={[remarkGfm, remarkReqBadges]} components={components}>
      {markdown}
    </Markdown>
  );
});

export const SrsMarkdown = memo(function SrsMarkdown({ className, ...props }: SrsMarkdownProps) {
  return (
    <div className={cn(SRS_MARKDOWN_STYLES, className)}>
      <MarkdownBody {...props} />
    </div>
  );
});

/** A chapter still being revealed: each block parses once and fades in, only the growing last block re-renders. */
export function SrsStreamingMarkdown({ markdown, className, ...props }: SrsMarkdownProps) {
  const blocks = splitBlocks(markdown);
  return (
    <div
      className={cn(
        SRS_MARKDOWN_STYLES,
        // The container's first/last-child margin reset, one level down past the block wrappers.
        "[&>*:first-child>*:first-child]:mt-0 [&>*:last-child>*:last-child]:mb-0",
        className,
      )}
    >
      {blocks.map((block, index) => (
        // Blocks only grow at the end, so an index key keeps finished blocks mounted; the
        // unstyled wrapper lets margins collapse exactly as in the finished chapter.
        <div key={index} className="motion-safe:animate-in motion-safe:fade-in motion-safe:duration-500">
          <MarkdownBody
            {...props}
            markdown={index === blocks.length - 1 ? closeOpenMarkers(block) : block}
          />
        </div>
      ))}
    </div>
  );
}
