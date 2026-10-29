"use client";

/**
 * Left pane — the project's knowledge graph, read-only.
 *
 * Reuses the same `GraphPanel` card as Steps 1 and 3 (same surface, header and
 * legend); the workspace owns loading and refreshing, this component only
 * renames the panel for the report phase and derives the legend/colours from
 * the project ontology.
 */

import { useMemo } from "react";

import { GraphPanel } from "@/components/graph";
import { colorForType, type GraphData } from "@/components/graph";
import { entityTypeNames } from "@/lib/graph-data";
import { useT } from "@/lib/i18n";
import type { Project } from "@/lib/types";
import { cn } from "@/lib/utils";

interface KnowledgePaneProps {
  graph: GraphData;
  project?: Project | null;
  loading?: boolean;
  onRefresh?: () => void | Promise<unknown>;
  className?: string;
  /** True while the pane is collapsed to zero width by a sibling view. */
  inert?: boolean;
}

export function KnowledgePane({
  graph,
  project,
  loading,
  onRefresh,
  className,
  inert,
}: KnowledgePaneProps) {
  const { t } = useT();
  const entityTypes = useMemo(() => entityTypeNames(project ?? null), [project]);
  const colorFn = useMemo(() => colorForType(entityTypes), [entityTypes]);

  return (
    <section className={cn("min-h-0 flex-col", className)} inert={inert}>
      <GraphPanel
        graph={graph}
        legendTypes={entityTypes}
        colorForType={colorFn}
        onRefresh={onRefresh}
        loading={loading}
        title={t("step4.graph.title")}
        subtitle={t("step4.graph.subtitle")}
        emptyHint={t("step4.graph.empty")}
        className="min-h-[540px] flex-1 lg:min-h-0"
      />
    </section>
  );
}
