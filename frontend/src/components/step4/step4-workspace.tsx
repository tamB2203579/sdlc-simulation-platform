"use client";

/**
 * Step 4 workspace — Report & Artifacts.
 *
 * Three independent panes:
 *   left   knowledge graph (read-only)
 *   centre report agent chat (streaming, read-only tools)
 *   right  SRS editor frame with a switch to the diagram canvas
 *
 * On `xl` and wider all three are side by side; below that the topbar switch
 * shows one pane at a time instead of stacking them vertically. Switching a
 * pane animates the widths (same easing as the Steps 1–3 track), so picking the
 * middle pane slides both neighbours outward and picking an edge pane expands
 * it across the row.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import Image from "next/image";
import Link from "next/link";
import { Columns3, FileText, MessageSquare, Share2, type LucideIcon } from "lucide-react";

import { getGraphData } from "@/api/graph";
import { getProject } from "@/api/projects";
import { getSimulation } from "@/api/simulation";
import { LanguageToggle } from "@/components/common/language-toggle";
import type { GraphData } from "@/components/graph";
import { KnowledgePane } from "@/components/step4/knowledge-pane";
import { ReportChatPane } from "@/components/step4/report-chat-pane";
import { ReportPane } from "@/components/step4/report-pane";
import { APP_NAME } from "@/lib/constants";
import { mapGraphData } from "@/lib/graph-data";
import { useT } from "@/lib/i18n";
import type { Project } from "@/lib/types";
import { cn } from "@/lib/utils";

const EMPTY_GRAPH: GraphData = { nodes: [], links: [] };

type Step4View = "split" | "graph" | "chat" | "report";
type Step4Pane = "graph" | "chat" | "report";

const VIEWS: { id: Step4View; Icon: LucideIcon }[] = [
  { id: "split", Icon: Columns3 },
  { id: "graph", Icon: Share2 },
  { id: "chat", Icon: MessageSquare },
  { id: "report", Icon: FileText },
];

/** Split-view proportions; a focused pane animates to full width. */
const SPLIT_WIDTH: Record<Step4Pane, string> = {
  graph: "xl:w-[26%]",
  chat: "xl:w-[40%]",
  report: "xl:w-[34%]",
};

interface Step4WorkspaceProps {
  simulationId: string;
  initialProjectId?: string;
}

export function Step4Workspace({ simulationId, initialProjectId }: Step4WorkspaceProps) {
  const { t } = useT();

  const [view, setView] = useState<Step4View>("split");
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
        if (mountedRef.current) setGraph(mapGraphData(data));
      } catch {
        // Built but unreadable, or never built: show the empty state, not a spinner.
        if (mountedRef.current) setGraph(EMPTY_GRAPH);
      } finally {
        if (mountedRef.current) setGraphLoading(false);
      }
    })();
  }, [initialProjectId, simulationId]);

  const refreshGraph = useCallback(async () => {
    if (!projectId) return;
    try {
      const data = await getGraphData(projectId);
      if (mountedRef.current) setGraph(mapGraphData(data));
    } catch {
      /* keep the current graph on failure */
    }
  }, [projectId]);

  const paneClass = (pane: Step4Pane): string => {
    const split = view === "split";
    const active = split || view === pane;
    // Below xl there is no room for three panes: split shows the chat alone.
    const shownBeneathXl = split ? pane === "chat" : active;

    return cn(
      "min-w-0 overflow-hidden transition-[width,opacity] duration-500 ease-[cubic-bezier(0.16,1,0.3,1)] motion-reduce:transition-none",
      shownBeneathXl ? "flex w-full" : "hidden",
      // Kept in the flex row at xl so the widths can interpolate.
      "xl:flex",
      split ? SPLIT_WIDTH[pane] : active ? "xl:w-full" : "xl:w-0",
      active ? "xl:opacity-100" : "xl:pointer-events-none xl:opacity-0",
    );
  };

  return (
    <div className="flex h-dvh flex-col overflow-hidden bg-background">
      <header className="flex h-16 shrink-0 items-center gap-4 border-b border-border/70 bg-card/85 px-6 backdrop-blur">
        {/* Brand + phase identity (left) */}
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
                onClick={() => setView(id)}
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

        {/* Language switch (right) */}
        <div className="flex min-w-0 flex-1 items-center justify-end">
          <LanguageToggle />
        </div>
      </header>

      <main
        className={cn(
          "flex min-h-0 flex-1 gap-5 p-5 transition-[gap] duration-500 ease-[cubic-bezier(0.16,1,0.3,1)] motion-reduce:transition-none",
          view !== "split" && "xl:gap-0",
        )}
      >
        <KnowledgePane
          graph={graph}
          project={project}
          loading={graphLoading}
          onRefresh={refreshGraph}
          className={paneClass("graph")}
          inert={view !== "split" && view !== "graph"}
        />
        <ReportChatPane
          simulationId={simulationId}
          projectId={projectId || undefined}
          graphId={graphId || undefined}
          className={paneClass("chat")}
          inert={view !== "split" && view !== "chat"}
        />
        <ReportPane
          simulationId={simulationId}
          className={paneClass("report")}
          inert={view !== "split" && view !== "report"}
        />
      </main>
    </div>
  );
}
