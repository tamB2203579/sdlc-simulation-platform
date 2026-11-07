"use client";

/**
 * Report & Artifacts workspace.
 *
 * Three independent panes:
 *   left   knowledge graph (read-only)
 *   centre report agent chat (streaming, read-only tools)
 *   right  SRS editor with a switch to the diagram canvas
 *
 * On `xl` and wider all three are side by side; below that the topbar switch
 * shows one pane at a time instead of stacking them vertically. Switching a
 * pane animates the widths (same easing as the other workspaces' track), so picking the
 * middle pane slides both neighbours outward and picking an edge pane expands
 * it across the row. Either outer pane can also be collapsed to give the
 * editor (or the agent) the whole row.
 *
 * The panes share one SRS document through `SrsSyncProvider`, which is also
 * what drives the compile status in the header.
 */

import { useCallback, useEffect, useRef, useState, type CSSProperties } from "react";
import Image from "next/image";
import Link from "next/link";
import {
  ArrowRight,
  Columns3,
  FileText,
  MessageSquare,
  Share2,
  type LucideIcon,
} from "lucide-react";

import { getGraphData } from "@/api/graph";
import { getProject } from "@/api/projects";
import { getSimulation } from "@/api/simulation";
import { LanguageToggle } from "@/components/common/language-toggle";
import type { GraphData } from "@/components/graph";
import { KnowledgePane } from "@/components/step4/knowledge-pane";
import { ReportChatPane } from "@/components/step4/report-chat-pane";
import { ReportPane } from "@/components/step4/report-pane";
import { SrsSyncProvider, useSrsSync } from "@/components/step4/srs-sync-context";
import type {
  Step4Pane,
  Step4View,
  Step4WorkspaceProps,
} from "@/components/step4/types";
import { APP_NAME } from "@/lib/constants";
import { mapGraphData } from "@/lib/graph-data";
import { useT } from "@/lib/i18n";
import type { Project } from "@/lib/types";
import { cn } from "@/lib/utils";

const EMPTY_GRAPH: GraphData = { nodes: [], links: [] };

const VIEWS: { id: Step4View; Icon: LucideIcon }[] = [
  { id: "split", Icon: Columns3 },
  { id: "graph", Icon: Share2 },
  { id: "chat", Icon: MessageSquare },
  { id: "report", Icon: FileText },
];

/**
 * Split-view proportions as flex-grow weights (30/30/40). flex-grow interpolates
 * between any two values, unlike width:auto, so every pane change animates in CSS.
 * The chat absorbs a collapsed pane's weight; literal classes so Tailwind emits them.
 */
const SPLIT_WEIGHT = { graph: 3, chat: 3, report: 4 } as const;
const GROW: Record<number, string> = {
  0: "xl:grow-0",
  1: "xl:grow",
  3: "xl:grow-[3]",
  4: "xl:grow-[4]",
  6: "xl:grow-[6]",
  7: "xl:grow-[7]",
  10: "xl:grow-[10]",
};

export function Step4Workspace({ simulationId, initialProjectId }: Step4WorkspaceProps) {
  return (
    <SrsSyncProvider simulationId={simulationId}>
      <Step4WorkspaceBody
        simulationId={simulationId}
        initialProjectId={initialProjectId}
      />
    </SrsSyncProvider>
  );
}

function Step4WorkspaceBody({ simulationId, initialProjectId }: Step4WorkspaceProps) {
  const { t } = useT();
  const { focusRequest, clauseRequest, setGraphNodes } = useSrsSync();

  const [view, setView] = useState<Step4View>("split");
  const [collapsed, setCollapsed] = useState({ graph: false, report: false });
  const [projectId, setProjectId] = useState(initialProjectId ?? "");
  const [graphId, setGraphId] = useState("");
  const [graph, setGraph] = useState<GraphData>(EMPTY_GRAPH);
  const [project, setProject] = useState<Project | null>(null);
  const [graphLoading, setGraphLoading] = useState(true);

  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  // Resolve the project + graph behind this simulation, then load the graph.
  useEffect(() => {
    (async () => {
      let resolvedProjectId = initialProjectId ?? "";
      let resolvedGraphId = "";

      try {
        const state = await getSimulation(simulationId);
        resolvedProjectId = resolvedProjectId || state.project_id || "";
        resolvedGraphId = state.graph_id ?? "";
        if (!mountedRef.current) return;
        setProjectId(resolvedProjectId);
        setGraphId(resolvedGraphId);
      } catch {
        /* the chat still works from the simulation id alone */
      }

      if (!resolvedProjectId) {
        if (mountedRef.current) setGraphLoading(false);
        return;
      }

      try {
        const project = await getProject(resolvedProjectId);
        if (!mountedRef.current) return;
        setProject(project);
        if (!resolvedGraphId && project.graph_id) {
          resolvedGraphId = project.graph_id;
          setGraphId(resolvedGraphId);
        }
      } catch {
        /* fall through to the graph request */
      }

      try {
        const data = await getGraphData(resolvedProjectId);
        if (mountedRef.current) {
          const mapped = mapGraphData(data);
          setGraph(mapped);
          setGraphNodes(mapped.nodes);
        }
      } catch {
        // Built but unreadable, or never built: show the empty state, not a spinner.
        if (mountedRef.current) {
          setGraph(EMPTY_GRAPH);
          setGraphNodes([]);
        }
      } finally {
        if (mountedRef.current) setGraphLoading(false);
      }
    })();
  }, [initialProjectId, setGraphNodes, simulationId]);

  const refreshGraph = useCallback(async () => {
    if (!projectId) return;
    try {
      const data = await getGraphData(projectId, true);
      if (mountedRef.current) {
        const mapped = mapGraphData(data);
        setGraph(mapped);
        setGraphNodes(mapped.nodes);
      }
    } catch {
      /* keep the current graph on failure */
    }
  }, [projectId, setGraphNodes]);

  // A cross-pane jump must be visible: reopen the pane it targets.
  const [seenFocusNonce, setSeenFocusNonce] = useState(0);
  if (focusRequest.nonce !== seenFocusNonce) {
    setSeenFocusNonce(focusRequest.nonce);
    if (focusRequest.nonce > 0) {
      setCollapsed((current) => (current.graph ? { ...current, graph: false } : current));
      setView((current) => (current === "chat" || current === "report" ? "split" : current));
    }
  }

  const [seenClauseRequest, setSeenClauseRequest] = useState<typeof clauseRequest>(null);
  if (clauseRequest !== seenClauseRequest) {
    setSeenClauseRequest(clauseRequest);
    if (clauseRequest) {
      setCollapsed((current) => (current.report ? { ...current, report: false } : current));
      setView((current) => (current === "chat" || current === "graph" ? "split" : current));
    }
  }

  const showPane = (pane: Step4Pane) => {
    if (pane === "graph" && collapsed.graph) {
      setCollapsed((current) => ({ ...current, graph: false }));
    }
    if (pane === "report" && collapsed.report) {
      setCollapsed((current) => ({ ...current, report: false }));
    }
    setView(pane);
  };

  const split = view === "split";
  const paneWeight = (pane: Step4Pane): number => {
    const isCollapsed = pane === "graph" ? collapsed.graph : pane === "report" ? collapsed.report : false;
    if (isCollapsed || (!split && view !== pane)) return 0;
    if (!split) return 1;
    let weight: number = SPLIT_WEIGHT[pane];
    if (pane === "chat") {
      if (collapsed.graph) weight += SPLIT_WEIGHT.graph;
      if (collapsed.report) weight += SPLIT_WEIGHT.report;
    }
    return weight;
  };
  // The pane's final width at xl, from the row's width (100cqw) minus the two gap-5 gaps.
  const targetWidth = (pane: Step4Pane): string | null => {
    const weight = paneWeight(pane);
    if (weight === 0) return null;
    return split ? `calc((100cqw - 2.5rem) * ${weight} / 10)` : "100cqw";
  };

  // A hiding pane keeps its last width, so its content does not reflow while it fades.
  const [paneWidth, setPaneWidth] = useState<Record<Step4Pane, string>>(() => ({
    graph: "calc((100cqw - 2.5rem) * 0.3)",
    chat: "calc((100cqw - 2.5rem) * 0.3)",
    report: "calc((100cqw - 2.5rem) * 0.4)",
  }));
  const nextPaneWidth: Record<Step4Pane, string> = {
    graph: targetWidth("graph") ?? paneWidth.graph,
    chat: targetWidth("chat") ?? paneWidth.chat,
    report: targetWidth("report") ?? paneWidth.report,
  };
  if (
    nextPaneWidth.graph !== paneWidth.graph ||
    nextPaneWidth.chat !== paneWidth.chat ||
    nextPaneWidth.report !== paneWidth.report
  ) {
    setPaneWidth(nextPaneWidth);
  }

  /** Outer slot: animates its flex-grow and clips; the pane inside sits at its final width. */
  const slotProps = (pane: Step4Pane) => {
    const weight = paneWeight(pane);
    // Below xl there is no room for three panes: split shows the chat alone.
    const shownBeneathXl = split ? pane === "chat" : view === pane;
    return {
      className: cn(
        // basis-0: the row is split purely by flex-grow, so the transition covers every change.
        // contain: one pane's relayout never spills into its neighbours.
        "min-w-0 basis-0 overflow-hidden [contain:layout_paint]",
        "transition-[flex-grow,opacity] duration-300 ease-in-out motion-reduce:transition-none",
        shownBeneathXl ? "flex grow" : "hidden",
        "xl:flex",
        GROW[weight],
        weight > 0 ? "xl:opacity-100" : "xl:opacity-0 xl:pointer-events-none",
      ),
      style: { "--pane-w": paneWidth[pane] } as CSSProperties,
    };
  };
  // Fixed width at xl: the clip animates, the content (text, CodeMirror, SVG) is laid out once.
  const PANE_CLASS = "flex w-full shrink-0 ring-inset xl:w-(--pane-w)";

  return (
    <div className="flex h-dvh flex-col overflow-hidden bg-background">
      <header className="relative z-40 flex h-16 shrink-0 items-center gap-4 border-b border-border/70 bg-card/85 px-6 backdrop-blur">
        <div className="flex min-w-0 flex-1 items-center gap-3">
          <Link href="/" className="flex shrink-0 items-center gap-2">
            <Image
              src="/agora-logo.png"
              alt={`${APP_NAME} logo`}
              width={32}
              height={32}
              className="size-8 rounded-md object-contain"
              priority
            />
            <span className="hidden font-heading text-xl font-bold tracking-tight md:inline">
              {APP_NAME}
            </span>
          </Link>
          <span className="hidden h-8 w-px bg-border md:block" aria-hidden />
          <div className="hidden min-w-0 md:block">
            <p className="font-mono text-[10px] font-semibold tracking-widest text-primary">
              {t("step4.phaseLabel")}
            </p>
            <p className="truncate font-heading text-sm font-semibold leading-tight">
              {t("step4.title")}
            </p>
          </div>
        </div>

        {/* Pane switch (centre) — same segmented control as the shared top bar */}
        <div
          role="tablist"
          aria-label={t("step4.viewAria")}
          className="flex shrink-0 items-center gap-1 rounded-xl border border-border bg-muted/60 p-1"
        >
          {VIEWS.map(({ id, Icon }) => {
            const active = view === id;
            return (
              <button
                key={id}
                type="button"
                role="tab"
                aria-selected={active}
                onClick={() =>
                  id === "split" ? setView("split") : showPane(id as Step4Pane)
                }
                title={t(`step4.panes.${id}`)}
                className={cn(
                  "inline-flex cursor-pointer items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm font-medium transition-all duration-200 active:scale-95",
                  active
                    ? "bg-card text-foreground shadow-sm ring-1 ring-foreground/10"
                    : "text-muted-foreground hover:bg-card/50 hover:text-foreground",
                )}
              >
                <Icon className="size-4" aria-hidden />
                <span className="hidden sm:inline">{t(`step4.panes.${id}`)}</span>
              </button>
            );
          })}
        </div>

        <div className="flex min-w-0 flex-1 items-center justify-end gap-3">
          <Link
            href={`/simulation/${simulationId}/review`}
            className="inline-flex items-center gap-1 rounded-lg border border-border px-2.5 py-1.5 text-xs font-medium transition-colors hover:bg-muted"
          >
            <span className="hidden lg:inline">{t("step4.toReview")}</span>
            <ArrowRight className="size-3.5" aria-hidden />
          </Link>
          <LanguageToggle />
        </div>
      </header>

      <main
        className={cn(
          "@container flex min-h-0 flex-1 gap-5 p-5 transition-[gap] duration-300 ease-in-out motion-reduce:transition-none",
          view !== "split" && "xl:gap-0",
        )}
      >
        <div {...slotProps("graph")}>
          <KnowledgePane
            graph={graph}
            project={project}
            loading={graphLoading}
            onRefresh={refreshGraph}
            className={PANE_CLASS}
            inert={view !== "split" && view !== "graph"}
          />
        </div>
        <div {...slotProps("chat")}>
          <ReportChatPane
            simulationId={simulationId}
            projectId={projectId || undefined}
            graphId={graphId || undefined}
            className={PANE_CLASS}
            inert={view !== "split" && view !== "chat"}
          />
        </div>
        <div {...slotProps("report")}>
          <ReportPane
            className={PANE_CLASS}
            inert={view !== "split" && view !== "report"}
          />
        </div>
      </main>
    </div>
  );
}
