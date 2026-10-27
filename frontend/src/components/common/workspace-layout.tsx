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

import { useState, type ReactNode } from "react";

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

  return (
    <div className="flex min-h-dvh flex-col overflow-x-hidden bg-background lg:h-dvh lg:min-h-0 lg:overflow-hidden">
      <WorkspaceTopbar view={view} onViewChange={setView} />

      <main className="w-full flex-1 overflow-x-hidden lg:min-h-0 lg:overflow-hidden">
        <div
          className={cn(
            "flex w-full flex-col transition-transform duration-500 ease-[cubic-bezier(0.16,1,0.3,1)] will-change-transform lg:h-full lg:min-h-0 lg:flex-row lg:items-stretch",
            view === "workbench" ? "workspace-track-workbench" : "lg:translate-x-0",
          )}
        >
          {/* Left — knowledge graph */}
          <div
            aria-hidden={view === "workbench"}
            className={cn(
              "relative flex w-full shrink-0 flex-col p-5 transition-all duration-500 ease-[cubic-bezier(0.16,1,0.3,1)] will-change-[width,opacity] lg:h-full lg:min-h-0 lg:pr-2.5",
              view === "graph" && "opacity-100 lg:w-full",
              view === "split" && "opacity-100 lg:w-1/2",
              view === "workbench" &&
                "pointer-events-none hidden opacity-0 lg:block lg:w-[50%] lg:opacity-100",
            )}
          >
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

          {/* Right — the step's own content */}
          <div
            aria-hidden={view === "graph"}
            className={cn(
              "flex w-full shrink-0 flex-col transition-all duration-500 ease-[cubic-bezier(0.16,1,0.3,1)] will-change-[width,opacity,margin] lg:h-full lg:min-h-0",
              view === "graph" &&
                "pointer-events-none hidden opacity-0 lg:block lg:w-[50%] lg:opacity-100",
              view === "split" && "opacity-100 lg:w-1/2",
              view === "workbench" && "opacity-100 lg:w-full",
            )}
          >
            <div className="flex w-full flex-col gap-5 p-5 lg:h-full lg:min-h-0 lg:pl-2.5">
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
