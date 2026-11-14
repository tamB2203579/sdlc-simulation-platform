"use client";

/** The writer's stages for the chapter in progress (lookups, synthesis, drafting), shown while the next part is written. */

import { useState } from "react";
import {
  Check,
  ChevronDown,
  ListChecks,
  Loader2,
  MessagesSquare,
  Network,
  RotateCcw,
  Search,
  Sparkles,
  TriangleAlert,
  type LucideIcon,
} from "lucide-react";

import type { ReportAgentStep } from "@/api/report";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

const TOOL_ICONS: Record<string, LucideIcon> = {
  search_graph: Network,
  search_transcript: MessagesSquare,
  query_requirements: ListChecks,
};

interface TimelineItem {
  key: string;
  Icon: LucideIcon;
  label: string;
  active: boolean;
  error?: boolean;
  thinking?: boolean;
}

interface SrsWritingIndicatorProps {
  /** Every step of the running compile; only the chapter in progress is shown. */
  steps: ReportAgentStep[];
  /** False before the first chapter arrives (the meeting is still being analyzed). */
  hasText: boolean;
}

/** The trailing run of steps that belong to one chapter. */
function currentChapter(steps: ReportAgentStep[]): ReportAgentStep[] {
  const title = steps.at(-1)?.section_title;
  let start = steps.length;
  while (start > 0 && steps[start - 1].section_title === title) start -= 1;
  return steps.slice(start);
}

export function SrsWritingIndicator({ steps, hasText }: SrsWritingIndicatorProps) {
  const { t } = useT();
  const [open, setOpen] = useState(true);
  const s = (key: string) => t(`step4.report.stream.steps.${key}`);

  const chapter = currentChapter(steps);
  const items: TimelineItem[] = [];
  let finished = false;

  chapter.forEach((step, index) => {
    const key = `${index}-${step.action}`;
    const name = String(step.details.name ?? "");
    if (step.action === "section_start") {
      items.push({ key, Icon: Sparkles, label: s("preparing"), active: false });
    } else if (step.action === "tool_call") {
      const Icon = TOOL_ICONS[name] ?? Search;
      items.push({ key, Icon, label: s(TOOL_ICONS[name] ? `tools.${name}` : "toolFallback"), active: true });
    } else if (step.action === "tool_result") {
      const lookup = [...items].reverse().find((item) => item.active && !item.thinking);
      if (!lookup) return;
      lookup.active = false;
      lookup.error = Boolean(step.details.error);
    } else if (step.action === "llm_request") {
      const done = Number(step.details.tool_calls ?? 0);
      const needed = Number(step.details.min_calls ?? 3);
      const label = done === 0 ? s("planning") : done >= needed ? s("synthesizing") : s("nextLookup");
      items.push({ key, Icon: Sparkles, label, active: true, thinking: true });
    } else if (step.action === "rejected") {
      const reason = String(step.details.reason ?? "");
      const label =
        reason === "tool_limit" ? s("limitReached") : reason === "format_check" ? s("revising") : s("needsMore");
      items.push({ key, Icon: RotateCcw, label, active: false });
    } else if (step.action === "section_complete") {
      finished = true;
      items.push({ key, Icon: Check, label: s("drafted"), active: false });
    }
  });

  // A thinking stage only matters while it is the latest; earlier ones are noise between the lookups.
  const shown = items.filter((item, index) => !(item.thinking && index < items.length - 1));
  for (const item of shown.slice(0, -1)) item.active = false;
  if (shown.length === 0) {
    shown.push({ key: "waiting", Icon: Sparkles, label: hasText ? s("next") : s("analyzing"), active: true });
  } else if (finished) {
    shown.push({ key: "next", Icon: Sparkles, label: s("next"), active: true });
  }

  const title = chapter[0]?.section_title;

  return (
    <div className="space-y-3 pt-2 motion-safe:animate-in motion-safe:fade-in motion-safe:duration-500">
      <div className="rounded-xl border border-border/70 bg-muted/30 px-3 py-2.5">
        <button
          type="button"
          onClick={() => setOpen((value) => !value)}
          aria-expanded={open}
          className="flex w-full min-w-0 items-center gap-2 text-left text-xs"
        >
          <Sparkles className="size-3.5 shrink-0 text-primary motion-safe:animate-pulse" aria-hidden />
          <span className="shrink-0 font-medium text-foreground">{s("title")}</span>
          {title ? <span className="truncate text-muted-foreground">· {title}</span> : null}
          <ChevronDown
            className={cn("ml-auto size-3.5 shrink-0 text-muted-foreground transition-transform", open && "rotate-180")}
            aria-hidden
          />
        </button>

        {open ? (
          <ol role="status" aria-live="polite" className="mt-2.5 space-y-2 border-l border-border/70 pl-3">
            {shown.map((item) => (
              <li
                key={item.key}
                className="relative min-w-0 text-xs motion-safe:animate-in motion-safe:fade-in motion-safe:slide-in-from-left-1 motion-safe:duration-300"
              >
                <span className="absolute -left-[19px] top-0.5 flex size-3.5 items-center justify-center rounded-full bg-card">
                  {item.active ? (
                    <Loader2 className="size-3 text-primary motion-safe:animate-spin" aria-hidden />
                  ) : item.error ? (
                    <TriangleAlert className="size-3 text-amber-600" aria-hidden />
                  ) : (
                    <item.Icon className="size-3 text-muted-foreground" aria-hidden />
                  )}
                </span>
                <span className={cn(item.active ? "text-foreground motion-safe:animate-pulse" : "text-muted-foreground")}>
                  {item.label}
                </span>
              </li>
            ))}
          </ol>
        ) : null}
      </div>

      <div className="space-y-2" aria-hidden>
        {["w-full", "w-3/5"].map((width) => (
          <div key={width} className={`h-3 rounded bg-muted motion-safe:animate-pulse ${width}`} />
        ))}
      </div>
    </div>
  );
}
