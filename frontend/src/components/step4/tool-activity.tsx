"use client";

/**
 * One collapsed chip per tool call, shown inside the assistant's message.
 *
 * The chip answers "what did the agent just look up, and did it work?" without
 * dumping the raw payload: running / done / failed, plus a one-line summary
 * with the result count. Expanding it reveals the tool input and output for
 * debugging a suspicious answer.
 */

import {
  AlertTriangle,
  Check,
  FileText,
  LayoutDashboard,
  ListChecks,
  Loader2,
  MessageSquareQuote,
  PenLine,
  Search,
  Workflow,
  type LucideIcon,
} from "lucide-react";

import type { ToolActivityProps } from "@/components/step4/types";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

const ICONS: Record<string, LucideIcon> = {
  query_knowledge_graph: Search,
  lookup_meeting_transcript: MessageSquareQuote,
  lookup_requirements: ListChecks,
  get_simulation_overview: LayoutDashboard,
  read_srs: FileText,
  rewrite_srs: PenLine,
  generate_diagram: Workflow,
};

function stringField(value: unknown, key: string): string {
  const field = asRecord(value)?.[key];
  return typeof field === "string" ? field : "";
}

function asRecord(value: unknown): Record<string, unknown> | null {
  return value && typeof value === "object" ? (value as Record<string, unknown>) : null;
}

function numberField(value: unknown, key: string): number | null {
  const field = asRecord(value)?.[key];
  return typeof field === "number" ? field : null;
}

function arrayLength(value: unknown, key: string): number | null {
  const field = asRecord(value)?.[key];
  return Array.isArray(field) ? field.length : null;
}

/** True when the tool returned `{ error }` instead of data. */
function hasErrorOutput(output: unknown): boolean {
  return typeof asRecord(output)?.error === "string";
}

export function ToolActivity({ name, state, input, output, errorText }: ToolActivityProps) {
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
    label = t("agent.tool.requirements", { count: numberField(output, "returned") ?? 0 });
  } else if (name === "query_knowledge_graph") {
    label = t("agent.tool.graph", { count: arrayLength(output, "entities") ?? 0 });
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

  const details = JSON.stringify(
    { input, ...(failed ? { error: errorText ?? asRecord(output)?.error } : { output }) },
    null,
    2,
  );

  return (
    <details className="group inline-block max-w-full align-top text-xs">
      <summary
        className={cn(
          "inline-flex cursor-pointer list-none items-center gap-1.5 rounded-full border px-2.5 py-1 font-medium transition-colors",
          failed
            ? "border-destructive/40 bg-destructive/10 text-destructive"
            : running
              ? "border-border bg-background/70 text-muted-foreground"
              : "border-border bg-background/70 text-muted-foreground hover:text-foreground",
        )}
      >
        {running ? (
          <Loader2 className="size-3.5 animate-spin" aria-hidden />
        ) : failed ? (
          <AlertTriangle className="size-3.5" aria-hidden />
        ) : (
          <Icon className="size-3.5" aria-hidden />
        )}
        <span className="truncate">{label}</span>
        {!running && !failed ? (
          <Check className="size-3 text-emerald-600 dark:text-emerald-400" aria-hidden />
        ) : null}
      </summary>
      <pre className="mt-1.5 max-h-56 max-w-full overflow-auto rounded-lg border border-border/70 bg-background/80 p-2 font-mono text-[11px] leading-relaxed text-muted-foreground">
        {details}
      </pre>
    </details>
  );
}
