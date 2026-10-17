"use client";

/**
 * Reusable knowledge-graph panel. Hosts the D3 force graph on a dotted canvas,
 * a header with view controls (edge labels, refresh, fullscreen), and a type
 * legend pinned bottom-left. Header/legend labels are configurable so each
 * phase can relabel the same panel (ontology topology, temporal memory, …).
 */

import { useMemo, useState } from "react";
import { ArrowRight, Loader2, Maximize2, RefreshCw, Share2, X } from "lucide-react";
import { ForceGraph } from "@/components/graph/force-graph";
import type {
  GraphColorFn,
  GraphData,
  GraphLink,
  GraphNode,
} from "@/components/graph/types";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

type SelectedGraphItem =
  | { kind: "node"; data: GraphNode }
  | { kind: "link"; data: GraphLink };

interface GraphPanelProps {
  graph: GraphData;
  /** Node types to list in the legend. */
  legendTypes: string[];
  colorForType: GraphColorFn;
  /** Optional refresh handler; the button is hidden when omitted. */
  onRefresh?: () => void;
  title?: string;
  subtitle?: string;
  legendLabel?: string;
  /** Shown centered when the graph has no nodes yet. */
  emptyHint?: string;
  /** When the graph is empty and work is in progress, show a waiting spinner. */
  loading?: boolean;
  className?: string;
}

export function GraphPanel({
  graph,
  legendTypes,
  colorForType,
  onRefresh,
  title,
  subtitle,
  legendLabel,
  emptyHint,
  loading = false,
  className,
}: GraphPanelProps) {
  const { t } = useT();
  const isEmpty = graph.nodes.length === 0;
  const [showEdgeLabels, setShowEdgeLabels] = useState(true);
  const [selectedItem, setSelectedItem] = useState<SelectedGraphItem | null>(
    null,
  );

  // Pick top 5 entity types ranked by node count in the built graph.
  const topLegendTypes = useMemo(() => {
    const counts = new Map<string, number>();
    for (const n of graph.nodes) {
      if (n.type) counts.set(n.type, (counts.get(n.type) ?? 0) + 1);
    }
    const base =
      legendTypes.length > 0 ? [...legendTypes] : Array.from(counts.keys());
    return base
      .sort((a, b) => (counts.get(b) ?? 0) - (counts.get(a) ?? 0))
      .slice(0, 5);
  }, [graph.nodes, legendTypes]);

  return (
    <section
      className={cn(
        "flex min-h-[540px] flex-col overflow-hidden rounded-xl bg-card ring-1 ring-foreground/10",
        className,
      )}
    >
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border/70 px-5 py-4">
        <div className="flex items-center gap-2.5">
          <span className="relative flex size-2.5">
            <span className="absolute inline-flex size-full animate-ping rounded-full bg-chart-3 opacity-60" />
            <span className="relative inline-flex size-2.5 rounded-full bg-chart-3" />
          </span>
          <div>
            <h2 className="font-heading text-sm font-semibold leading-tight">
              {title ?? t("graphPanel.title")}
            </h2>
            <p className="font-mono text-[11px] tracking-wide text-muted-foreground">
              {subtitle ?? t("graphPanel.subtitle")}
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <EdgeLabelToggle checked={showEdgeLabels} onChange={setShowEdgeLabels} />
          <div className="h-5 w-px bg-border" />
          {onRefresh && (
            <button
              type="button"
              onClick={onRefresh}
              className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-border bg-background px-2.5 text-xs font-medium text-foreground/80 transition-colors hover:bg-muted"
            >
              <RefreshCw className="size-3.5" aria-hidden />
              {t("graphPanel.refresh")}
            </button>
          )}
          <button
            type="button"
            aria-label={t("graphPanel.fullscreenAria")}
            className="inline-flex size-8 items-center justify-center rounded-lg border border-border bg-background text-foreground/80 transition-colors hover:bg-muted"
          >
            <Maximize2 className="size-3.5" aria-hidden />
          </button>
        </div>
      </div>

      {/* Canvas */}
      <div className="graph-dotgrid relative min-h-0 flex-1 overflow-hidden">
        <ForceGraph
          nodes={graph.nodes}
          links={graph.links}
          colorForType={colorForType}
          showEdgeLabels={showEdgeLabels}
          selectedNodeId={
            selectedItem?.kind === "node" ? selectedItem.data.id : null
          }
          selectedLinkId={
            selectedItem?.kind === "link" ? selectedItem.data.id : null
          }
          onSelectNode={(node) => setSelectedItem({ kind: "node", data: node })}
          onSelectLink={(link) => setSelectedItem({ kind: "link", data: link })}
          onClearSelection={() => setSelectedItem(null)}
          className="absolute inset-0 h-full w-full"
        />

        {isEmpty && (
          <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center gap-4 p-6">
            {loading ? (
              <Loader2
                className="size-8 animate-spin text-primary/60"
                aria-hidden
              />
            ) : (
              /* Graph glyph shown when the panel is idle/empty */
              <Share2 className="size-10 text-muted-foreground/25" aria-hidden />
            )}
            <p className="max-w-xs text-center text-sm text-muted-foreground">
              {emptyHint ?? t("graphPanel.emptyDefault")}
            </p>
          </div>
        )}

        {/* Brand-themed Node / Relationship Details Popup */}
        {selectedItem && (
          <GraphItemDetailPopup
            item={selectedItem}
            colorForType={colorForType}
            onClose={() => setSelectedItem(null)}
          />
        )}

        {/* Legend: only displayed once the prior knowledge graph has been built (top 5 entity types) */}
        {!isEmpty && topLegendTypes.length > 0 && (
          <div className="absolute bottom-5 left-5 max-w-[calc(100%-2.5rem)] rounded-xl border border-border/80 bg-card/95 px-4 py-3 shadow-md ring-1 ring-foreground/5 backdrop-blur-md">
            <p className="mb-2.5 border-b border-border/60 pb-1.5 font-mono text-xs font-semibold tracking-wider text-primary">
              {(legendLabel ?? t("graphPanel.legendLabel")).toUpperCase()}
            </p>
            <ul className="grid grid-cols-2 gap-x-5 gap-y-2 sm:grid-cols-3">
              {topLegendTypes.map((type) => (
                <li
                  key={type}
                  title={type}
                  className="flex items-center gap-2.5 text-xs"
                >
                  <span
                    className="size-2.5 shrink-0 rounded-full shadow-2xs"
                    style={{ backgroundColor: colorForType(type) }}
                    aria-hidden
                  />
                  <span className="truncate font-medium text-foreground">
                    {type}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </section>
  );
}

/** Brand-styled detail popup for a clicked graph node or relationship edge. */
function GraphItemDetailPopup({
  item,
  colorForType,
  onClose,
}: {
  item: SelectedGraphItem;
  colorForType: GraphColorFn;
  onClose: () => void;
}) {
  const { t } = useT();
  const isNode = item.kind === "node";
  const rawAttrs = item.data.attributes ?? {};
  const attrEntries = Object.entries(rawAttrs).filter(
    ([key, val]) =>
      val !== null &&
      val !== undefined &&
      val !== "" &&
      key !== "name" &&
      key !== "fact" &&
      key !== "edge_type",
  );

  return (
    <aside className="absolute top-4 right-4 z-10 flex max-h-[calc(100%-8.5rem)] w-80 max-w-[calc(100%-2rem)] flex-col overflow-hidden rounded-xl border border-primary/25 bg-card/95 shadow-lg ring-1 ring-primary/10 backdrop-blur-md animate-in fade-in slide-in-from-top-1 duration-150">
      {/* Header */}
      <div className="flex items-center justify-between border-b border-primary/15 bg-accent/70 px-4 py-2.5">
        <div className="flex min-w-0 items-center gap-2">
          <span
            className={cn(
              "shrink-0 rounded-md px-2 py-0.5 font-mono text-[10px] font-semibold tracking-wider uppercase shadow-2xs",
              isNode
                ? "bg-gradient-brand text-primary-foreground"
                : "border border-brand-secondary/40 bg-brand-secondary/15 text-primary",
            )}
          >
            {isNode ? t("graphPanel.nodeBadge") : t("graphPanel.relationBadge")}
          </span>
          {isNode ? (
            <span className="inline-flex min-w-0 items-center gap-1.5 rounded-full border border-primary/20 bg-card px-2 py-0.5 font-mono text-[11px] font-semibold text-primary">
              <span
                className="size-2 shrink-0 rounded-full"
                style={{ backgroundColor: colorForType(item.data.type) }}
                aria-hidden
              />
              <span className="truncate">{item.data.type}</span>
            </span>
          ) : (
            <span className="truncate font-mono text-xs font-bold text-primary">
              {item.data.type}
            </span>
          )}
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label={t("graphPanel.closeAria")}
          className="inline-flex size-6 shrink-0 cursor-pointer items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-primary/10 hover:text-primary"
        >
          <X className="size-3.5" aria-hidden />
        </button>
      </div>

      {/* Body */}
      <div className="flex-1 space-y-3.5 overflow-y-auto p-4">
        {isNode ? (
          <>
            <div>
              <span className="mb-1 block font-mono text-[10px] font-semibold tracking-widest text-muted-foreground uppercase">
                {t("graphPanel.entityName")}
              </span>
              <p className="font-heading text-sm font-bold text-foreground">
                {item.data.label}
              </p>
            </div>

            {item.data.summary && (
              <div className="border-t border-dashed border-primary/20 pt-3">
                <span className="mb-1.5 flex items-center gap-1.5 font-mono text-[10px] font-semibold tracking-widest text-primary uppercase">
                  <span className="size-1.5 rounded-full bg-brand-secondary" aria-hidden />
                  {t("graphPanel.summary")}
                </span>
                <p className="text-xs leading-relaxed text-foreground/85">
                  {item.data.summary}
                </p>
              </div>
            )}
          </>
        ) : (
          <>
            <div>
              <span className="mb-1.5 flex items-center gap-1.5 font-mono text-[10px] font-semibold tracking-widest text-primary uppercase">
                <span className="size-1.5 rounded-full bg-brand-secondary" aria-hidden />
                {t("graphPanel.connection")}
              </span>
              <div className="flex flex-wrap items-center gap-1.5 rounded-lg border border-primary/20 bg-accent/40 px-3 py-2 font-mono text-xs">
                <span className="rounded-md border border-border bg-card px-2 py-0.5 font-semibold text-foreground shadow-2xs">
                  {item.data.sourceName || t("graphPanel.source")}
                </span>
                <ArrowRight
                  className="size-3.5 shrink-0 text-brand-secondary"
                  aria-hidden
                />
                <span className="rounded-md border border-primary/25 bg-card px-2 py-0.5 font-semibold text-primary shadow-2xs">
                  {item.data.targetName || t("graphPanel.target")}
                </span>
              </div>
            </div>

            {item.data.fact && (
              <div className="border-t border-dashed border-primary/20 pt-3">
                <span className="mb-1.5 flex items-center gap-1.5 font-mono text-[10px] font-semibold tracking-widest text-primary uppercase">
                  <span className="size-1.5 rounded-full bg-chart-3" aria-hidden />
                  {t("graphPanel.fact")}
                </span>
                <p className="text-xs leading-relaxed text-foreground/85">
                  {item.data.fact}
                </p>
              </div>
            )}
          </>
        )}

        {attrEntries.length > 0 && (
          <div className="border-t border-dashed border-primary/20 pt-3">
            <span className="mb-2 flex items-center gap-1.5 font-mono text-[10px] font-semibold tracking-widest text-primary uppercase">
              <span className="size-1.5 rounded-full bg-chart-3" aria-hidden />
              {t("graphPanel.attributes")}
            </span>
            <div className="flex flex-col gap-1.5">
              {attrEntries.map(([key, val]) => (
                <div
                  key={key}
                  className="flex flex-wrap items-baseline justify-between gap-2 rounded-lg border border-border/80 bg-muted/60 px-3 py-1.5 text-xs"
                >
                  <span className="font-mono font-semibold text-primary">
                    {key}
                  </span>
                  <span className="font-mono text-[11px] break-all text-foreground/85">
                    {typeof val === "object" ? JSON.stringify(val) : String(val)}
                  </span>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </aside>
  );
}

/** Compact pill toggle matching the "Show Edge Labels" control in the design. */
function EdgeLabelToggle({
  checked,
  onChange,
}: {
  checked: boolean;
  onChange: (next: boolean) => void;
}) {
  const { t } = useT();
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      onClick={() => onChange(!checked)}
      className="inline-flex items-center gap-2 rounded-lg px-1 text-xs font-medium text-foreground/80"
    >
      <span className="hidden sm:inline">{t("graphPanel.showEdgeLabels")}</span>
      <span
        className={cn(
          "relative inline-flex h-5 w-9 items-center rounded-full transition-colors",
          checked ? "bg-primary" : "bg-muted-foreground/30",
        )}
      >
        <span
          className={cn(
            "inline-block size-4 rounded-full bg-white shadow transition-transform",
            checked ? "translate-x-4" : "translate-x-0.5",
          )}
        />
      </span>
    </button>
  );
}
