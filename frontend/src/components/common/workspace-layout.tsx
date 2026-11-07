"use client";

/**
 * Shared step workspace shell. Owns the pieces every step repeats — the topbar,
 * the graph/split/workbench view state, the draggable split, the left graph
 * panel and the bottom system dashboard — and leaves one slot, `rightPanel`,
 * for the step's own content. A new step renders its panel inside this layout
 * instead of re-implementing the track:
 *
 *   <WorkspaceLayout graph={...} logs={logs} onClearLogs={clear}
 *     rightPanel={<MyStepPanel ... />} />
 */

import { useState, type CSSProperties, type ReactNode } from "react";

import { GraphPanel } from "@/components/graph";
import type { GraphColorFn, GraphData } from "@/components/graph/types";
import {
  SystemDashboard,
  type LogLine,
  type LiveStatus,
} from "@/components/common/system-dashboard";
import {
  WorkspaceTopbar,
  type WorkspaceView,
} from "@/components/common/workspace-topbar";
import { cn } from "@/lib/utils";

interface WorkspaceLayoutProps {
  /** Left panel: the knowledge graph and its legend. */
  graph: GraphData;
  legendTypes: string[];
  colorForType: GraphColorFn;
  onRefreshGraph?: () => void | Promise<unknown>;
  graphEmptyHint?: string;
  graphLoading?: boolean;
  /** Capsule text shown over the graph while it updates in the background. */
  graphLiveHint?: string;
  /** Dismissible reminder shown once graphLiveHint goes away. */
  graphLiveDoneHint?: string;
  /** Right rail: the step's own content, stacked above the system dashboard. */
  rightPanel: ReactNode;
  logs: LogLine[];
  onClearLogs: () => void;
  initialView?: WorkspaceView;
  liveStatus?: LiveStatus;
}

export function WorkspaceLayout({
  graph,
  legendTypes,
  colorForType,
  onRefreshGraph,
  graphEmptyHint,
  graphLoading,
  graphLiveHint,
  graphLiveDoneHint,
  rightPanel,
  logs,
  onClearLogs,
  initialView = "split",
  liveStatus,
}: WorkspaceLayoutProps) {
  const [view, setView] = useState<WorkspaceView>(initialView);

  // Final lg width of each pane; a hiding pane keeps its last one so its content does not reflow.
  const target = (shown: boolean) => (!shown ? null : view === "split" ? "50cqw" : "100cqw");
  const [paneWidth, setPaneWidth] = useState({ graph: "50cqw", work: "50cqw" });
  const nextPaneWidth = {
    graph: target(view !== "workbench") ?? paneWidth.graph,
    work: target(view !== "graph") ?? paneWidth.work,
  };
  if (nextPaneWidth.graph !== paneWidth.graph || nextPaneWidth.work !== paneWidth.work) {
    setPaneWidth(nextPaneWidth);
  }

  /**
   * Outer slot: animates flex-grow (pure CSS) and clips; the pane inside sits at its
   * final width, so text, graph and dashboard are laid out once instead of every frame.
   */
  const slotClass = (shown: boolean) =>
    cn(
      "flex min-w-0 flex-col lg:basis-0 lg:overflow-hidden lg:[contain:layout_paint]",
      "transition-[flex-grow,opacity] duration-300 ease-in-out motion-reduce:transition-none",
      shown ? "lg:grow lg:opacity-100" : "hidden lg:flex lg:grow-0 lg:opacity-0 lg:pointer-events-none",
    );
  const PANE_CLASS = "flex w-full shrink-0 flex-col lg:h-full lg:min-h-0 lg:w-(--pane-w)";

  return (
    <div className="flex min-h-dvh flex-col overflow-x-hidden bg-background lg:h-dvh lg:min-h-0 lg:overflow-hidden">
      <WorkspaceTopbar view={view} onViewChange={setView} />

      <main className="@container w-full flex-1 overflow-x-hidden lg:min-h-0 lg:overflow-hidden">
        <div className="flex w-full flex-col lg:h-full lg:min-h-0 lg:flex-row lg:items-stretch">
          <div
            aria-hidden={view === "workbench"}
            className={slotClass(view !== "workbench")}
            style={{ "--pane-w": paneWidth.graph } as CSSProperties}
          >
            <div className={cn(PANE_CLASS, "relative p-5 lg:pr-2.5")}>
              <GraphPanel
                graph={graph}
                legendTypes={legendTypes}
                colorForType={colorForType}
                onRefresh={onRefreshGraph}
                emptyHint={graphEmptyHint}
                loading={graphLoading}
                liveHint={graphLiveHint}
                liveDoneHint={graphLiveDoneHint}
                className="min-h-[540px] flex-1 lg:min-h-0"
              />
            </div>
          </div>

          {/* Right — the step's own content */}
          <div
            aria-hidden={view === "graph"}
            className={slotClass(view !== "graph")}
            style={{ "--pane-w": paneWidth.work } as CSSProperties}
          >
            <div className={cn(PANE_CLASS, "gap-5 p-5 lg:pl-2.5")}>
              <div className="flex flex-col lg:min-h-0 lg:flex-1 lg:overflow-y-auto">
                {rightPanel}
              </div>
              <SystemDashboard
                logs={logs}
                onClear={onClearLogs}
                liveStatus={liveStatus}
                className="lg:shrink-0"
              />
            </div>
          </div>
        </div>
      </main>
    </div>
  );
}
