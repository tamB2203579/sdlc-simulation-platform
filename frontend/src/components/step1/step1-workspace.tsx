"use client";

/**
 * Step 1 workspace shell. Implements the 4-step Optimistic Navigation flow:
 *   1. Home stashes files + requirement in `useProjectStore` and pushes `/project/new`.
 *   2. `Step1Workspace` detects `projectId === "new"` on mount (`handleNewProject`)
 *      or loads an existing project (`loadExistingProject`) on F5 / direct visit.
 *   3. Calls `POST /api/graph/ontology/generate` (`createProject`), then clears the
 *      transient store (`clearPendingUpload`) and updates local state.
 *   4. Calls `router.replace("/project/" + newProject.project_id, { scroll: false })`
 *      so `/project/new` is replaced in the History Stack without reloading the page
 *      or losing in-memory state, then automatically starts the GraphRAG build.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { toast } from "sonner";
import { ApiError } from "@/api/client";
import {
  buildGraph,
  getBuildStatus,
  getGraphData,
  type BuildStatus,
} from "@/api/graph";
import { createProject, getProject } from "@/api/projects";
import { useProjectStore } from "@/stores/project-store";
import { GraphPanel, colorForType, type GraphData } from "@/components/graph";
import {
  SystemDashboard,
  type LogLine,
} from "@/components/common/system-dashboard";
import { PhaseStepper, type BuildState } from "@/components/step1/phase-stepper";
import {
  WorkspaceTopbar,
  type WorkspaceView,
} from "@/components/common/workspace-topbar";
import {
  entityTypeNames,
  graphStats,
  mapGraphData,
  phaseSteps,
  relationTypeNames,
} from "@/lib/step1-data";
import type { Project } from "@/lib/types";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

const EMPTY_GRAPH: GraphData = { nodes: [], links: [] };
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
const LOG_LEVEL: Record<BuildStatus, LogLine["level"]> = {
  pending: "info",
  processing: "info",
  completed: "success",
  failed: "warn",
};

export function Step1Workspace({
  projectId: initialProjectId,
}: {
  projectId: string;
}) {
  const router = useRouter();
  const { t } = useT();
  const getPendingUpload = useProjectStore((s) => s.getPendingUpload);
  const clearPendingUpload = useProjectStore((s) => s.clearPendingUpload);
  const setCurrentProject = useProjectStore((s) => s.setCurrentProject);

  const [currentId, setCurrentId] = useState(initialProjectId);
  const [project, setProject] = useState<Project | null>(null);
  const [graphData, setGraphData] = useState<GraphData | null>(null);
  const [view, setView] = useState<WorkspaceView>("split");
  const [logs, setLogs] = useState<LogLine[]>([]);

  const [isGeneratingOntology, setIsGeneratingOntology] = useState(
    initialProjectId === "new",
  );
  const [buildState, setBuildState] = useState<BuildState>("idle");
  const [buildProgress, setBuildProgress] = useState(0);
  const [buildMessage, setBuildMessage] = useState("");
  const buildingRef = useRef(false);
  const initTriggeredRef = useRef(false);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const appendLog = useCallback(
    (level: LogLine["level"], message: string) => {
      setLogs((prev) => [
        ...prev,
        {
          id: `l${prev.length + 1}`,
          time: new Date().toLocaleTimeString("en-GB", { hour12: false }),
          level,
          message,
        },
      ]);
    },
    [],
  );

  const loadGraph = useCallback(
    async (targetProjectId: string) => {
      try {
        const g = await getGraphData(targetProjectId);
        if (!mountedRef.current) return;
        setGraphData(mapGraphData(g));
        appendLog(
          "info",
          t("workspace.log.graphLoaded", {
            nodes: g.node_count,
            edges: g.edge_count,
          }),
        );
      } catch {
        if (mountedRef.current) setGraphData(null);
      }
    },
    [appendLog, t],
  );

  const pollBuildTask = useCallback(
    async (activeProjectId: string, taskId: string) => {
      buildingRef.current = true;
      setBuildState("building");

      let lastMessage = "";
      try {
        for (;;) {
          const task = await getBuildStatus(taskId);
          if (!mountedRef.current) return;
          setBuildProgress(task.progress);
          setBuildMessage(task.message);
          if (task.message && task.message !== lastMessage) {
            appendLog(LOG_LEVEL[task.status], task.message);
            lastMessage = task.message;
          }
          if (task.status === "completed") {
            const [p, g] = await Promise.allSettled([
              getProject(activeProjectId),
              getGraphData(activeProjectId),
            ]);
            if (!mountedRef.current) return;
            if (p.status === "fulfilled") {
              setProject(p.value);
              setCurrentProject(p.value);
            }
            if (g.status === "fulfilled") {
              setGraphData(mapGraphData(g.value));
            }
            setBuildState("done");
            appendLog("success", t("workspace.log.buildComplete"));
            break;
          }
          if (task.status === "failed") {
            setBuildState("error");
            setBuildMessage(task.error || t("workspace.log.buildFailed"));
            appendLog("warn", task.error || t("workspace.log.buildFailed"));
            break;
          }
          await sleep(1500);
        }
      } catch (error) {
        if (!mountedRef.current) return;
        const msg =
          error instanceof ApiError
            ? error.message
            : t("workspace.log.pollFailed");
        setBuildState("error");
        setBuildMessage(msg);
        appendLog("warn", msg);
      } finally {
        buildingRef.current = false;
      }
    },
    [appendLog, setCurrentProject, t],
  );

  const handleBuild = useCallback(
    async (targetProjectId?: string) => {
      const activeProjectId =
        targetProjectId || project?.project_id || currentId;
      if (!activeProjectId || activeProjectId === "new") return;
      if (buildingRef.current) return;
      buildingRef.current = true;
      setBuildState("building");
      setBuildProgress(0);
      setBuildMessage(t("workspace.log.startingBuild"));
      appendLog("info", t("workspace.log.initBuild"));

      try {
        const res = await buildGraph(activeProjectId);
        if (!mountedRef.current) return;

        if (res.reused && res.graph_id) {
          const updatedProject = await getProject(activeProjectId);
          if (!mountedRef.current) return;
          setProject(updatedProject);
          setCurrentProject(updatedProject);

          if (updatedProject.status === "graph_completed") {
            await loadGraph(activeProjectId);
            setBuildState("done");
            buildingRef.current = false;
            return;
          }
        }

        appendLog(
          "info",
          t("workspace.log.buildStarted", { taskId: res.task_id }),
        );
        await pollBuildTask(activeProjectId, res.task_id);
      } catch (error) {
        if (!mountedRef.current) return;
        const msg =
          error instanceof ApiError
            ? error.message
            : t("workspace.log.buildRequestFailed");
        setBuildState("error");
        setBuildMessage(msg);
        appendLog("warn", msg);
        buildingRef.current = false;
      }
    },
    [appendLog, currentId, loadGraph, pollBuildTask, project?.project_id, setCurrentProject, t],
  );

  // One-time initialization on mount (mirrors `onMounted(() => initProject())`).
  // Guarded by `initTriggeredRef` so `router.replace("/project/proj_xxx")`
  // updating `initialProjectId` does not re-trigger or cancel the active flow.
  useEffect(() => {
    if (initTriggeredRef.current) return;
    initTriggeredRef.current = true;

    const handleNewProject = async () => {
      const pending = getPendingUpload();
      if (
        !pending.isPending ||
        (pending.files.length === 0 && !pending.description.trim())
      ) {
        toast.error(t("workspace.toast.noPending"));
        router.replace("/");
        return;
      }

      setIsGeneratingOntology(true);
      appendLog("info", t("workspace.log.startOntology"));

      try {
        const newProject = await createProject({
          description: pending.description,
          files: pending.files,
        });
        if (!mountedRef.current) return;

        // Step 3: Clean up temporary RAM store and update state with real project_id
        clearPendingUpload();
        setCurrentId(newProject.project_id);
        setProject(newProject);
        setCurrentProject(newProject);
        setIsGeneratingOntology(false);

        // Step 4: Replace `/project/new` with `/project/proj_xxxx` in History Stack
        // without reloading the page or losing component state.
        router.replace(`/project/${newProject.project_id}`, { scroll: false });

        const entityCount = newProject.ontology?.entity_types?.length ?? 0;
        const relCount = newProject.ontology?.edge_types?.length ?? 0;
        appendLog(
          "success",
          t("workspace.log.ontologyGenerated", {
            id: newProject.project_id,
            entities: entityCount,
            relations: relCount,
          }),
        );

        // Automatically kick off Step 1.2: Build Knowledge Graph
        await handleBuild(newProject.project_id);
      } catch (error) {
        if (!mountedRef.current) return;
        setIsGeneratingOntology(false);
        const msg =
          error instanceof ApiError
            ? error.message
            : t("workspace.log.ontologyFailed");
        appendLog("warn", msg);
        toast.error(msg);
      }
    };

    const loadExistingProject = async (targetId: string) => {
      appendLog("info", t("workspace.log.loadingProject", { id: targetId }));
      try {
        const p = await getProject(targetId);
        if (!mountedRef.current) return;
        setProject(p);
        setCurrentProject(p);
        appendLog("info", t("workspace.log.projectLoaded", { status: p.status }));

        if (p.status === "ontology_generated" && !p.graph_id) {
          await handleBuild(p.project_id);
        } else if (p.status === "graph_building" && p.graph_build_task_id) {
          await pollBuildTask(p.project_id, p.graph_build_task_id);
        } else if (p.status === "graph_completed") {
          setBuildState("done");
          await loadGraph(p.project_id);
        } else if (p.status === "failed") {
          setBuildState("error");
          setBuildMessage(p.error || t("workspace.log.projectBuildFailed"));
          appendLog("warn", p.error || t("workspace.log.projectBuildFailed"));
        }
      } catch (error) {
        if (!mountedRef.current) return;
        setProject(null);
        const msg =
          error instanceof ApiError
            ? error.message
            : t("workspace.log.loadFailed");
        appendLog("warn", msg);
      }
    };

    if (initialProjectId === "new") {
      void handleNewProject();
    } else {
      void loadExistingProject(initialProjectId);
    }
  }, [
    appendLog,
    clearPendingUpload,
    getPendingUpload,
    handleBuild,
    initialProjectId,
    loadGraph,
    pollBuildTask,
    router,
    setCurrentProject,
    t,
  ]);

  const entityTypes = useMemo(() => entityTypeNames(project), [project]);
  const relationTypes = useMemo(() => relationTypeNames(project), [project]);
  const colorFn = useMemo(() => colorForType(entityTypes), [entityTypes]);
  const steps = useMemo(() => phaseSteps(project), [project]);

  const stats = useMemo(() => {
    const base = graphStats(project);
    return graphData
      ? {
          nodes: graphData.nodes.length,
          edges: graphData.links.length,
          schemaTypes: base.schemaTypes,
        }
      : base;
  }, [project, graphData]);

  const canBuild =
    Boolean(project?.ontology?.entity_types?.length) &&
    buildState !== "building";

  const refreshGraph = useCallback(async () => {
    const activeProjectId = project?.project_id || currentId;
    if (!activeProjectId || activeProjectId === "new") return;
    await loadGraph(activeProjectId);
  }, [currentId, loadGraph, project?.project_id]);

  function handleProceed() {
    appendLog("info", t("workspace.log.proceeding"));
  }

  const emptyHint = canBuild
    ? t("workspace.emptyHintCanBuild")
    : t("workspace.emptyHintCannot");

  return (
    <div className="flex min-h-dvh flex-col bg-background overflow-x-hidden">
      <WorkspaceTopbar view={view} onViewChange={setView} />

      <main className="mx-auto w-full max-w-[1440px] flex-1 p-5 overflow-x-hidden">
        {/* Sliding layout track: handles push transitions across Graph / Split / Workbench */}
        <div
          className={cn(
            "flex w-full flex-col lg:flex-row lg:items-stretch transition-transform duration-500 ease-[cubic-bezier(0.16,1,0.3,1)] will-change-transform",
            view === "workbench"
              ? "workspace-track-workbench"
              : "lg:translate-x-0",
          )}
        >
          {/* Left Column: Graph Panel (pushes in from the left, pushes out to the left) */}
          <div
            aria-hidden={view === "workbench"}
            className={cn(
              "w-full shrink-0 flex flex-col transition-all duration-500 ease-[cubic-bezier(0.16,1,0.3,1)] will-change-[width,opacity]",
              view === "graph" && "lg:w-full opacity-100",
              view === "split" && "lg:w-[calc(60%-0.625rem)] opacity-100",
              view === "workbench" &&
                "pointer-events-none opacity-0 lg:opacity-100 lg:w-[calc(60%-0.625rem)] hidden lg:block",
            )}
          >
            <GraphPanel
              graph={graphData ?? EMPTY_GRAPH}
              legendTypes={entityTypes}
              colorForType={colorFn}
              onRefresh={refreshGraph}
              emptyHint={emptyHint}
              loading={isGeneratingOntology || buildState === "building"}
              className="flex-1 min-h-[640px]"
            />
          </div>

          {/* Right Column: Workbench (pushes in from the right edge, pushes out to the right) */}
          <div
            aria-hidden={view === "graph"}
            className={cn(
              "w-full shrink-0 flex flex-col transition-all duration-500 ease-[cubic-bezier(0.16,1,0.3,1)] will-change-[width,opacity,margin]",
              view === "graph" &&
                "pointer-events-none opacity-0 lg:opacity-100 lg:ml-5 lg:w-[calc(40%-0.625rem)] hidden lg:block",
              view === "split" &&
                "mt-5 opacity-100 lg:mt-0 lg:ml-5 lg:w-[calc(40%-0.625rem)]",
              view === "workbench" &&
                "mt-0 opacity-100 lg:ml-5 lg:w-full",
            )}
          >
            <div className="flex w-full flex-col gap-5">
              <PhaseStepper
                steps={steps}
                ontology={project?.ontology}
                entityTypes={entityTypes}
                relationTypes={relationTypes}
                stats={stats}
                isGeneratingOntology={isGeneratingOntology}
                buildState={buildState}
                buildProgress={buildProgress}
                buildMessage={buildMessage}
                canBuild={canBuild}
                onBuild={() => handleBuild()}
                onProceed={handleProceed}
              />
              <SystemDashboard logs={logs} onClear={() => setLogs([])} />
            </div>
          </div>
        </div>
      </main>
    </div>
  );
}
