"use client";

/** Knowledge-graph panel: force graph, header controls and type legend; labels are configurable per phase. */

import { useMemo, useRef, useState } from "react";
import { Brain, FileText, Info, Loader2, RefreshCw, Scan, Share2, X } from "lucide-react";
import {
  ConnectionPill,
  DetailLabel,
  KindBadge,
  PopupCloseButton,
} from "@/components/common/detail-popup";
import {
  ForceGraph,
  type ForceGraphHandle,
} from "@/components/graph/force-graph";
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
  legendTypes: string[];
  colorForType: GraphColorFn;
  /** Optional refresh handler; the button is hidden when omitted. */
  onRefresh?: () => void | Promise<unknown>;
  title?: string;
  subtitle?: string;
  legendLabel?: string;
  hideLegend?: boolean;
  /** Show the three most common node types in a footer below the canvas. */
  compactLegend?: boolean;
  /** Shown centered when the graph has no nodes yet. */
  emptyHint?: string;
  /** When the graph is empty and work is in progress, show a waiting spinner. */
  loading?: boolean;
  /** Shown in a breathing capsule while the graph is being updated in the background. */
  liveHint?: string;
  /** Shown, until dismissed, once liveHint goes away: the graph may still be catching up. */
  liveDoneHint?: string;
  className?: string;
  focusNodeIds?: string[] | ReadonlySet<string> | null;
  focusRequest?: { nonce: number } | null;
  focusMaxZoom?: number;
  /** Called when the canvas background is clicked, so owners can lift the focus. */
  onClearFocus?: () => void;
  onOpenRequirement?: (nodeId: string) => void;
}

export function GraphPanel({
  graph,
  legendTypes,
  colorForType,
  onRefresh,
  title,
  subtitle,
  legendLabel,
  hideLegend = false,
  compactLegend = false,
  emptyHint,
  loading = false,
  liveHint,
  liveDoneHint,
  className,
  focusNodeIds,
  focusRequest,
  focusMaxZoom,
  onClearFocus,
  onOpenRequirement,
}: GraphPanelProps) {
  const { t } = useT();
  const isEmpty = graph.nodes.length === 0;
  // When the live update ends, swap the capsule for a dismissible reminder.
  const isLive = Boolean(liveHint);
  const [wasLive, setWasLive] = useState(isLive);
  const [showDone, setShowDone] = useState(false);
  if (isLive !== wasLive) {
    setWasLive(isLive);
    setShowDone(!isLive && Boolean(liveDoneHint));
  }
  const graphRef = useRef<ForceGraphHandle>(null);
  // A refresh reads the whole graph from Zep, which takes seconds: spin the button meanwhile.
  const [refreshing, setRefreshing] = useState(false);
  async function handleRefresh() {
    if (!onRefresh || refreshing) return;
    setRefreshing(true);
    try {
      await onRefresh();
    } finally {
      setRefreshing(false);
    }
  }
  const [showEdgeLabels, setShowEdgeLabels] = useState(true);
  const [selectedItem, setSelectedItem] = useState<SelectedGraphItem | null>(
    null,
  );

  // Rank entity types by node count in the built graph.
  const topLegendTypes = useMemo(() => {
    const counts = new Map<string, number>();
    for (const n of graph.nodes) {
      if (n.type) counts.set(n.type, (counts.get(n.type) ?? 0) + 1);
    }
    const base =
      compactLegend || legendTypes.length === 0
        ? [...counts.keys()]
        : [...legendTypes];
    return base
      .sort((a, b) => (counts.get(b) ?? 0) - (counts.get(a) ?? 0))
      .slice(0, compactLegend ? 3 : 5);
  }, [graph.nodes, legendTypes, compactLegend]);


  const legend = !hideLegend && !isEmpty && topLegendTypes.length > 0 && (
    <div
      className={cn(
        compactLegend
          ? "flex shrink-0 flex-wrap items-center gap-x-3 gap-y-1 border-t border-border/70 px-3 py-1.5"
          : "absolute bottom-5 left-5 max-w-[calc(100%-2.5rem)] rounded-xl border border-border/80 bg-card/95 px-4 py-3 shadow-md ring-1 ring-foreground/5",
      )}
    >
      <p className={cn(
        "text-[10px] font-semibold tracking-wider text-primary",
        !compactLegend && "mb-2",
      )}>
        {(legendLabel ?? t("graphPanel.legendLabel")).toUpperCase()}
      </p>
      <ul className={compactLegend
        ? "flex min-w-0 flex-wrap gap-x-3 gap-y-1"
        : "grid grid-cols-2 gap-x-5 gap-y-2 sm:grid-cols-3"}>
        {topLegendTypes.map((type) => (
          <li
            key={type}
            title={type}
            className={cn(
              "flex items-center text-[11px]",
              compactLegend ? "min-w-0 max-w-full gap-1.5" : "gap-2",
            )}
          >
            <span
              className="size-2 shrink-0 rounded-full shadow-2xs"
              style={{ backgroundColor: colorForType(type) }}
              aria-hidden
            />
            <span className="truncate font-medium text-foreground">{type}</span>
          </li>
        ))}
      </ul>
    </div>
  );

  return (
    <section
      className={cn(
        "flex min-h-[540px] flex-col overflow-hidden rounded-xl bg-card ring-1 ring-foreground/10",
        className,
      )}
    >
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
            <p className="text-[11px] tracking-wide text-muted-foreground">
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
              onClick={handleRefresh}
              disabled={refreshing}
              aria-busy={refreshing}
              className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-border bg-background px-2.5 text-xs font-medium text-foreground/80 transition-colors hover:bg-muted disabled:cursor-wait disabled:opacity-70"
            >
              <RefreshCw className={cn("size-3.5", refreshing && "animate-spin")} aria-hidden />
              {t("graphPanel.refresh")}
            </button>
          )}
          <button
            type="button"
            onClick={() => graphRef.current?.fitView()}
            disabled={isEmpty}
            aria-label={t("graphPanel.fitViewAria")}
            className="inline-flex size-8 items-center justify-center rounded-lg border border-border bg-background text-foreground/80 transition-colors hover:bg-muted disabled:cursor-not-allowed disabled:opacity-40"
          >
            <Scan className="size-3.5" aria-hidden />
          </button>
        </div>
      </div>

      <div
        className="graph-dotgrid relative min-h-0 flex-1 overflow-hidden"
        onClick={(e) => {
          if (e.target === e.currentTarget) {
            setSelectedItem(null);
            onClearFocus?.();
          }
        }}
      >
        <ForceGraph
          ref={graphRef}
          nodes={graph.nodes}
          links={graph.links}
          colorForType={colorForType}
          showEdgeLabels={showEdgeLabels}
          focusNodeIds={focusNodeIds}
          focusNonce={focusRequest?.nonce}
          focusMaxZoom={focusMaxZoom}
          selectedNodeId={
            selectedItem?.kind === "node" ? selectedItem.data.id : null
          }
          selectedLinkId={
            selectedItem?.kind === "link" ? selectedItem.data.id : null
          }
          onSelectNode={(node) => setSelectedItem({ kind: "node", data: node })}
          onSelectLink={(link) => setSelectedItem({ kind: "link", data: link })}
          onClearSelection={() => {
            setSelectedItem(null);
            onClearFocus?.();
          }}
          className="absolute inset-0 h-full w-full"
        />

        {isEmpty && (
          <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center gap-4 p-6 select-none">
            {loading && liveHint ? (
              <div className="flex flex-col items-center text-center animate-in fade-in duration-300">
                {/* Knowledge synthesis radar effect */}
                <div className="relative mb-5 flex size-32 items-center justify-center">
                  <span className="absolute size-32 animate-ping rounded-full border border-primary/20 bg-primary/5 opacity-40 duration-1000" />
                  <span className="absolute size-24 animate-[spin_12s_linear_infinite] rounded-full border border-dashed border-primary/40" />
                  <span className="absolute size-16 animate-pulse rounded-full border border-primary/50 bg-primary/10 shadow-[0_0_20px_rgba(56,189,248,0.25)]" />

                  <span className="absolute -top-1 left-7 size-2 animate-pulse rounded-full bg-sky-400 shadow-[0_0_8px_#38bdf8]" />
                  <span className="absolute top-9 -right-1 size-2 animate-pulse rounded-full bg-emerald-400 shadow-[0_0_8px_#34d399]" />
                  <span className="absolute -bottom-1 right-7 size-2 animate-pulse rounded-full bg-amber-400 shadow-[0_0_8px_#f59e0b]" />
                  <span className="absolute bottom-9 -left-1 size-2 animate-pulse rounded-full bg-purple-400 shadow-[0_0_8px_#c084fc]" />

                  <div className="relative flex size-10 items-center justify-center rounded-full border border-primary/40 bg-background/90 shadow-md">
                    <Brain className="size-5 animate-pulse text-primary" aria-hidden />
                  </div>
                </div>

                <h3 className="font-heading text-sm font-bold tracking-tight text-foreground">
                  {t("graphPanel.synthesisTitle")}
                </h3>
                <p className="mt-1.5 max-w-xs text-xs leading-relaxed text-muted-foreground">
                  {t("graphPanel.synthesisDesc")}
                </p>
              </div>
            ) : loading ? (
              <>
                <Loader2
                  className="size-8 animate-spin text-primary/60"
                  aria-hidden
                />
                <p className="max-w-xs text-center text-sm text-muted-foreground">
                  {emptyHint ?? t("graphPanel.emptyDefault")}
                </p>
              </>
            ) : (
              <>
                <Share2 className="size-10 text-muted-foreground/25" aria-hidden />
                <p className="max-w-xs text-center text-sm text-muted-foreground">
                  {emptyHint ?? t("graphPanel.emptyDefault")}
                </p>
              </>
            )}
          </div>
        )}

        {/* Brand-themed Node / Relationship Details Popup */}
        {selectedItem && (
          <GraphItemDetailPopup
            item={selectedItem}
            colorForType={colorForType}
            onClose={() => setSelectedItem(null)}
            onOpenRequirement={onOpenRequirement}
          />
        )}

        {/* Live-update capsule, centred above the legend: the graph keeps growing while work runs */}
        {liveHint && !isEmpty && (
          <div
            role="status"
            className="pointer-events-none absolute bottom-40 left-1/2 z-10 inline-flex max-w-[calc(100%-2.5rem)] -translate-x-1/2 items-center gap-2.5 rounded-full border border-white/10 bg-black/80 px-5 py-2.5 text-[13px] font-medium tracking-wide text-white shadow-lg"
          >
            <Brain className="animate-graph-breathe size-[18px] shrink-0 text-emerald-400" aria-hidden />
            <span className="truncate">{liveHint}</span>
          </div>
        )}

        {/* After the run: Zep may still be processing the last episodes */}
        {showDone && liveDoneHint && !liveHint && !isEmpty && (
          <div
            role="status"
            className="absolute bottom-40 left-1/2 z-10 inline-flex max-w-[calc(100%-2.5rem)] -translate-x-1/2 items-center gap-2.5 rounded-full border border-white/10 bg-black/80 py-2 pr-2 pl-5 text-[13px] font-medium tracking-wide text-white shadow-lg"
          >
            <Info className="size-[18px] shrink-0" aria-hidden />
            <span className="truncate">{liveDoneHint}</span>
            <button
              type="button"
              onClick={() => setShowDone(false)}
              aria-label={t("graphPanel.closeAria")}
              className="inline-flex size-6 shrink-0 cursor-pointer items-center justify-center rounded-full bg-white/20 transition hover:scale-110 hover:bg-white/35"
            >
              <X className="size-3.5" aria-hidden />
            </button>
          </div>
        )}

        {!compactLegend && legend}
      </div>
      {compactLegend && legend}
    </section>
  );
}

/** Brand-styled detail popup for a clicked graph node or relationship edge. */
function GraphItemDetailPopup({
  item,
  colorForType,
  onClose,
  onOpenRequirement,
}: {
  item: SelectedGraphItem;
  colorForType: GraphColorFn;
  onClose: () => void;
  onOpenRequirement?: (nodeId: string) => void;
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
    <aside className="absolute top-4 right-4 z-10 flex max-h-[calc(100%-8.5rem)] w-80 max-w-[calc(100%-2rem)] flex-col overflow-hidden rounded-xl border border-primary/25 bg-card/95 shadow-lg ring-1 ring-primary/10 animate-in fade-in slide-in-from-top-1 duration-150">
      <div className="flex items-center justify-between border-b border-primary/15 bg-accent/70 px-4 py-2.5">
        <div className="flex min-w-0 items-center gap-2">
          <KindBadge primary={isNode}>
            {isNode ? t("graphPanel.nodeBadge") : t("graphPanel.relationBadge")}
          </KindBadge>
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
        <PopupCloseButton onClick={onClose} label={t("graphPanel.closeAria")} />
      </div>

      <div className="flex-1 space-y-3.5 overflow-y-auto p-4">
        {isNode ? (
          <>
            <div>
              <span className="mb-1 block text-[10px] font-semibold tracking-widest text-muted-foreground uppercase">
                {t("graphPanel.entityName")}
              </span>
              <p className="font-heading text-sm font-bold text-foreground">
                {item.data.label}
              </p>
              {onOpenRequirement ? (
                <button
                  type="button"
                  onClick={() => onOpenRequirement(item.data.id)}
                  className="mt-2 inline-flex items-center gap-1.5 rounded-lg border border-primary/30 bg-primary/10 px-2.5 py-1 text-xs font-semibold text-primary transition-colors hover:bg-primary/20"
                >
                  <FileText className="size-3.5" aria-hidden />
                  {t("graphPanel.openInSrs")}
                </button>
              ) : null}
            </div>

            {item.data.summary && (
              <div className="border-t border-dashed border-primary/20 pt-3">
                <DetailLabel className="mb-1.5">{t("graphPanel.summary")}</DetailLabel>
                <p className="text-xs leading-relaxed text-foreground/85">
                  {item.data.summary}
                </p>
              </div>
            )}
          </>
        ) : (
          <>
            <div>
              <DetailLabel className="mb-1.5">{t("graphPanel.connection")}</DetailLabel>
              <ConnectionPill
                source={item.data.sourceName || t("graphPanel.source")}
                target={item.data.targetName || t("graphPanel.target")}
              />
            </div>

            {item.data.fact && (
              <div className="border-t border-dashed border-primary/20 pt-3">
                <DetailLabel tone="tertiary" className="mb-1.5">
                  {t("graphPanel.fact")}
                </DetailLabel>
                <p className="text-xs leading-relaxed text-foreground/85">
                  {item.data.fact}
                </p>
              </div>
            )}
          </>
        )}

        {attrEntries.length > 0 && (
          <div className="border-t border-dashed border-primary/20 pt-3">
            <DetailLabel tone="tertiary">{t("graphPanel.attributes")}</DetailLabel>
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
