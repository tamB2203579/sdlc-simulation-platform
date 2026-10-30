"use client";

/**
 * One chip per tool call, shown inside the assistant's message.
 *
 * The chip answers "what did the agent just look up, and did it work?":
 * running / done / failed, plus a one-line label with the result count. A
 * finished call with something to show opens into a readable summary of its
 * result (see tool-summary.tsx); the raw payload is never shown.
 */

import {
  AlertTriangle,
  Check,
  ChevronRight,
  FileText,
  Globe,
  LayoutDashboard,
  ListChecks,
  Loader2,
  MessageSquareQuote,
  PenLine,
  Search,
  Sparkles,
  Workflow,
  type LucideIcon,
} from "lucide-react";

import {
  ToolSummary,
  arrayLength,
  asRecord,
  numberField,
  stringField,
  toolSummary,
} from "@/components/step4/tool-summary";
import type { ToolActivityProps } from "@/components/step4/types";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

const ICONS: Record<string, LucideIcon> = {
  quick_search: Search,
  insight_forge: Sparkles,
  panorama_search: Globe,
  lookup_meeting_transcript: MessageSquareQuote,
  lookup_requirements: ListChecks,
  get_simulation_overview: LayoutDashboard,
  read_srs: FileText,
  rewrite_srs: PenLine,
  generate_diagram: Workflow,
};

/** True when the tool returned `{ error }` instead of data. */
function hasErrorOutput(output: unknown): boolean {
  return typeof asRecord(output)?.error === "string";
}

export function ToolActivity({ name, state, output }: ToolActivityProps) {
  const { t } = useT();

  const failed = state === "output-error" || hasErrorOutput(output);
  const running = state === "input-streaming" || state === "input-available";
  const Icon = ICONS[name] ?? Search;

  let label: string;
  if (failed) {
    label = t("agent.tool.failed");
  } else if (running) {
    label = t("agent.tool.running");
  } else if (name === "lookup_meeting_transcript") {
    label = t("agent.tool.transcript", { count: numberField(output, "returned") ?? 0 });
  } else if (name === "lookup_requirements") {
    // Only include=items carries a count; threads, stats and project lookups would read as zero.
    label = t("agent.tool.requirements");
  } else if (name === "quick_search") {
    label = t("agent.tool.quickSearch", { count: arrayLength(output, "edges") ?? 0 });
  } else if (name === "insight_forge") {
    label = t("agent.tool.insightForge", { count: arrayLength(output, "entities") ?? 0 });
  } else if (name === "panorama_search") {
    label = t("agent.tool.panorama", { count: arrayLength(output, "active_facts") ?? 0 });
  } else if (name === "get_simulation_overview") {
    label = t("agent.tool.overview");
  } else if (name === "read_srs") {
    const title = stringField(output, "title");
    label = title ? t("agent.tool.srsSection", { title }) : t("agent.tool.srsOutline");
  } else if (name === "rewrite_srs") {
    label = t("agent.tool.rewrite");
  } else if (name === "generate_diagram") {
    label =
      stringField(output, "status") === "completed"
        ? t("agent.tool.diagram", { title: stringField(output, "title") })
        : t("agent.tool.diagramPending");
  } else {
    label = t("agent.tool.generic", { name });
  }

  const blocks = !failed && !running ? toolSummary(name, output, t) : [];
  const expandable = blocks.length > 0;

  const chip = (
    <span
      className={cn(
        "inline-flex max-w-full items-center gap-1.5 rounded-full border px-2.5 py-1 font-medium transition-colors",
        failed
          ? "border-destructive/40 bg-destructive/10 text-destructive"
          : "border-border bg-background/70 text-muted-foreground",
        expandable &&
          "cursor-pointer group-hover:border-foreground/20 group-hover:text-foreground group-open:border-foreground/20 group-open:text-foreground",
      )}
    >
      {running ? (
        <Loader2 className="size-3.5 shrink-0 animate-spin" aria-hidden />
      ) : failed ? (
        <AlertTriangle className="size-3.5 shrink-0" aria-hidden />
      ) : (
        <Icon className="size-3.5 shrink-0" aria-hidden />
      )}
      <span className="truncate">{label}</span>
      {!running && !failed ? (
        <Check className="size-3 shrink-0 text-emerald-600 dark:text-emerald-400" aria-hidden />
      ) : null}
      {expandable ? (
        <ChevronRight
          className="size-3 shrink-0 transition-transform group-open:rotate-90"
          aria-hidden
        />
      ) : null}
    </span>
  );

  if (!expandable) {
    return <span className="inline-block max-w-full align-top text-xs">{chip}</span>;
  }

  return (
    <details className="group inline-block max-w-full align-top text-xs open:block open:w-full">
      <summary className="inline-flex max-w-full list-none [&::-webkit-details-marker]:hidden">
        {chip}
      </summary>
      <div className="mt-1.5 max-h-72 overflow-y-auto rounded-xl border border-border/70 bg-background/80 p-3 leading-relaxed">
        <ToolSummary blocks={blocks} />
      </div>
    </details>
  );
}
