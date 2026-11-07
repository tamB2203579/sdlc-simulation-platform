"use client";

/**
 * Left pane — the project's knowledge graph, read-only.
 *
 * Reuses the same `GraphPanel` card as the knowledge base and meeting workspaces (same surface, header and
 * legend); the workspace owns loading and refreshing, this component only
 * renames the panel for the report phase and derives the legend/colours from
 * the project ontology.
 *
 * It is also the graph half of the two-way SRS sync: a requirement badge in the
 * editor asks the panel to zoom to its grounding nodes, and a node's popup can
 * jump back into the document. The reverse lookup is rarely one-to-one — a
 * single entity may ground several requirements — so a node with more than one
 * match opens a small chooser instead of guessing.
 */

import { useMemo, useState } from "react";
import { FileText, X } from "lucide-react";
import { toast } from "sonner";

import { colorForType, GraphPanel } from "@/components/graph";
import { useSrsSync } from "@/components/step4/srs-sync-context";
import type { KnowledgePaneProps } from "@/components/step4/types";
import type { ReportRequirement } from "@/api/report";
import { entityTypeNames } from "@/lib/graph-data";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

/** Trim a requirement statement to a readable one-liner for the chooser. */
function preview(requirement: ReportRequirement): string {
  const text = (requirement.statement ?? "").replace(/\s+/g, " ").trim();
  return text.length > 120 ? `${text.slice(0, 117)}…` : text;
}

export function KnowledgePane({
  graph,
  project,
  loading,
  onRefresh,
  className,
  inert,
  hideLegend,
}: KnowledgePaneProps) {
  const { t } = useT();
  const { focusNodeIds, focusRequest, nodeToReqs, openRequirement, focusGraph, setActiveRequirementId } =
    useSrsSync();
  const entityTypes = useMemo(() => entityTypeNames(project ?? null), [project]);
  const colorFn = useMemo(() => colorForType(entityTypes), [entityTypes]);

  const [choices, setChoices] = useState<{
    nodeLabel: string;
    requirements: ReportRequirement[];
  } | null>(null);

  // Node → requirement is one-to-many: open directly when unambiguous, ask when
  // not, and say so when the node grounds nothing in the compiled document.
  const handleOpenRequirement = (nodeId: string) => {
    const matches = nodeToReqs.get(nodeId) ?? [];
    if (matches.length === 0) {
      toast.info(t("step4.report.sync.noRequirement"));
      return;
    }
    if (matches.length === 1) {
      openRequirement(matches[0].req_id);
      return;
    }
    const label = graph.nodes.find((node) => node.id === nodeId)?.label ?? nodeId;
    setChoices({ nodeLabel: label, requirements: matches });
  };

  return (
    <section className={cn("relative min-h-0 flex-col", className)} inert={inert}>
      <GraphPanel
        graph={graph}
        legendTypes={entityTypes}
        colorForType={colorFn}
        onRefresh={onRefresh}
        loading={loading}
        hideLegend={hideLegend}
        title={t("step4.graph.title")}
        subtitle={t("step4.graph.subtitle")}
        emptyHint={t("step4.graph.empty")}
        focusNodeIds={focusNodeIds}
        focusRequest={focusRequest}
        onClearFocus={() => {
          setActiveRequirementId(null);
          focusGraph([]);
        }}
        onOpenRequirement={handleOpenRequirement}
        className="min-h-[540px] flex-1 lg:min-h-0"
      />

      {choices ? (
        <div
          className="absolute inset-0 z-20 flex items-center justify-center bg-background/60 p-4 backdrop-blur-sm"
          role="dialog"
          aria-modal="true"
          aria-label={t("step4.report.sync.chooserTitle")}
          onClick={() => setChoices(null)}
        >
          <div
            className="flex max-h-full w-full max-w-sm flex-col overflow-hidden rounded-xl border border-border bg-card shadow-xl ring-1 ring-foreground/10 animate-in fade-in zoom-in-95 duration-150"
            onClick={(event) => event.stopPropagation()}
          >
            <div className="flex items-start justify-between gap-3 border-b border-border/70 px-4 py-3">
              <div className="min-w-0">
                <p className="font-heading text-sm font-semibold">
                  {t("step4.report.sync.chooserTitle")}
                </p>
                <p className="truncate font-mono text-[11px] text-muted-foreground">
                  {choices.nodeLabel}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setChoices(null)}
                aria-label={t("step4.report.sync.chooserClose")}
                className="inline-flex size-7 shrink-0 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
              >
                <X className="size-3.5" aria-hidden />
              </button>
            </div>

            <ul className="min-h-0 flex-1 space-y-1 overflow-y-auto p-2">
              {choices.requirements.map((requirement) => (
                <li key={requirement.req_id}>
                  <button
                    type="button"
                    onClick={() => {
                      setChoices(null);
                      openRequirement(requirement.req_id);
                    }}
                    className="flex w-full items-start gap-2 rounded-lg px-2.5 py-2 text-left transition-colors hover:bg-muted/70"
                  >
                    <FileText
                      className="mt-0.5 size-3.5 shrink-0 text-muted-foreground"
                      aria-hidden
                    />
                    <span className="min-w-0 space-y-0.5">
                      <span className="block font-mono text-[11px] font-semibold text-primary">
                        {requirement.req_id}
                      </span>
                      <span className="block text-xs leading-relaxed text-foreground/80">
                        {preview(requirement)}
                      </span>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          </div>
        </div>
      ) : null}
    </section>
  );
}
