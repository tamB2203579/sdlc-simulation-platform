"use client";

/**
 * Knowledge base workspace shell. Implements the 4-step Optimistic Navigation flow:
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
import { colorForType, type GraphData } from "@/components/graph";
import { type LogLine, type LiveStatus } from "@/components/common/system-dashboard";
import { WorkspaceLayout } from "@/components/common/workspace-layout";
import { KnowledgeBasePanel } from "@/components/step1/knowledge-base-panel";
import type { BuildState, PhaseStep } from "@/components/step1/types";
import {
  entityTypeNames,
  mapGraphData,
  relationTypeNames,
} from "@/lib/graph-data";
import { openSimulation } from "@/lib/open-simulation";
import type { Project } from "@/lib/types";
import { useT } from "@/lib/i18n";

const EMPTY_GRAPH: GraphData = { nodes: [], links: [] };

/** GraphRAG build counts: real graph counts (0 before build) + schema types. */
function graphStats(project: Project | null) {
  const entityCount = project?.ontology?.entity_types?.length ?? 0;
  const edgeTypeCount = project?.ontology?.edge_types?.length ?? 0;
  return {
    nodes: project?.graph_node_count ?? 0,
    edges: project?.graph_edge_count ?? 0,
    schemaTypes: entityCount + edgeTypeCount,
  };
}

/** Derive the three knowledge base step statuses from the project's lifecycle status. */
function phaseSteps(project: Project | null): PhaseStep[] {
  const status = project?.status;
  const ontologyDone =
    Boolean(project?.ontology?.entity_types?.length) ||
    status === "ontology_generated" ||
    status === "graph_building" ||
    status === "graph_completed";
  const graphDone = status === "graph_completed";
  return [
    { index: "01", status: ontologyDone ? "completed" : "in_progress" },
    {
      index: "02",
      status: graphDone
        ? "completed"
        : status === "graph_building"
          ? "in_progress"
          : ontologyDone
            ? "ready"
            : "pending",
    },
    { index: "03", status: graphDone ? "ready" : "pending" },
  ];
}
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
const LOG_LEVEL: Record<BuildStatus, LogLine["level"]> = {
  pending: "info",
  processing: "info",
  completed: "success",
  failed: "warn",
};

/** The server's message for API errors, else a translated fallback. */
const errorMessage = (error: unknown, fallback: string) =>
  error instanceof ApiError ? error.message : fallback;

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
  const [logs, setLogs] = useState<LogLine[]>([]);

  const [isGeneratingOntology, setIsGeneratingOntology] = useState(
    initialProjectId === "new",
  );
  const [buildState, setBuildState] = useState<BuildState>("idle");
  const [buildProgress, setBuildProgress] = useState(0);
  const [buildMessage, setBuildMessage] = useState("");
  const [liveStatus, setLiveStatus] = useState<LiveStatus | undefined>(undefined);
  const [proceeding, setProceeding] = useState(false);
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

  const applyProject = useCallback(
    (p: Project) => {
      setProject(p);
      setCurrentProject(p);
    },
    [setCurrentProject],
  );

  const failBuild = useCallback(
    (message: string) => {
      setBuildState("error");
      setBuildMessage(message);
      appendLog("warn", message);
    },
    [appendLog],
  );

  const loadGraph = useCallback(
    async (targetProjectId: string, fresh = false) => {
      try {
        const g = await getGraphData(targetProjectId, fresh);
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

      const startTime = Date.now();
      let lastLoggedMessage = "";
      try {
        for (;;) {
          const task = await getBuildStatus(taskId);
          if (!mountedRef.current) return;
          setBuildProgress(task.progress);
          setBuildMessage(task.message);

          const elapsedSec = Math.floor((Date.now() - startTime) / 1000);
          if (task.status === "processing" || task.status === "pending") {
            setLiveStatus({
              message: task.message || t("graphPanel.liveBuilding"),
              elapsedSeconds: elapsedSec,
            });
          }

          // Distinguish continuous status vs landmark milestone logs while task is active
          if (task.status !== "completed" && task.status !== "failed") {
            const isHighFrequency =
              task.message.startsWith("Extracting entities") ||
              task.message.startsWith("Zep processing") ||
              task.message.startsWith("Waiting for Zep");

            if (task.message && task.message !== lastLoggedMessage) {
              if (!isHighFrequency) {
                appendLog(LOG_LEVEL[task.status], task.message);
                lastLoggedMessage = task.message;
              } else if (
                !lastLoggedMessage.startsWith("Extracting entities") &&
                !lastLoggedMessage.startsWith("Zep processing") &&
                !lastLoggedMessage.startsWith("Waiting for Zep")
              ) {
                appendLog(LOG_LEVEL[task.status], task.message);
                lastLoggedMessage = task.message;
              }
            }
          }

          if (task.status === "completed") {
            setLiveStatus(undefined);
            const [p, g] = await Promise.allSettled([
              getProject(activeProjectId),
              getGraphData(activeProjectId, true),
            ]);
            if (!mountedRef.current) return;
            if (p.status === "fulfilled") applyProject(p.value);
            if (g.status === "fulfilled") {
              setGraphData(mapGraphData(g.value));
              appendLog(
                "info",
                t("workspace.log.graphLoaded", {
                  nodes: g.value.node_count,
                  edges: g.value.edge_count,
                }),
              );
            }
            setBuildState("done");
            appendLog("success", t("workspace.log.buildComplete"));
            break;
          }
          if (task.status === "failed") {
            setLiveStatus(undefined);
            failBuild(task.error || t("workspace.log.buildFailed"));
            break;
          }
          await sleep(1500);
        }
      } catch (error) {
        if (!mountedRef.current) return;
        setLiveStatus(undefined);
        failBuild(errorMessage(error, t("workspace.log.pollFailed")));
      } finally {
        buildingRef.current = false;
      }
    },
    [appendLog, applyProject, failBuild, t],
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
          applyProject(updatedProject);

          if (updatedProject.status === "graph_completed") {
            await loadGraph(activeProjectId);
            setBuildState("done");
            appendLog("success", t("workspace.log.graphLoadedSuccess"));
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
        failBuild(errorMessage(error, t("workspace.log.buildRequestFailed")));
        buildingRef.current = false;
      }
    },
    [appendLog, applyProject, currentId, failBuild, loadGraph, pollBuildTask, project?.project_id, t],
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

        // Clean up temporary RAM store and update state with real project_id
        clearPendingUpload();
        setCurrentId(newProject.project_id);
        applyProject(newProject);
        setIsGeneratingOntology(false);

        // Replace `/project/new` with `/project/proj_xxxx` in History Stack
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

        const skipped = newProject.skipped_files ?? [];
        if (skipped.length > 0) {
          // A toast, because the log restarts when the URL changes to the new project.
          toast.warning(t("workspace.toast.filesSkipped", { n: skipped.length }), {
            description: skipped.map((file) => `${file.filename}: ${file.reason}`).join("; "),
            duration: 15_000,
          });
        }

        // Start the knowledge graph build automatically
        await handleBuild(newProject.project_id);
      } catch (error) {
        if (!mountedRef.current) return;
        setIsGeneratingOntology(false);
        const msg = errorMessage(error, t("workspace.log.ontologyFailed"));
        appendLog("warn", msg);
        toast.error(msg);
      }
    };

    const loadExistingProject = async (targetId: string) => {
      appendLog("info", t("workspace.log.loadingProject", { id: targetId }));
      try {
        const p = await getProject(targetId);
        if (!mountedRef.current) return;
        applyProject(p);
        appendLog("info", t("workspace.log.projectLoaded", { status: p.status }));

        if (p.status === "ontology_generated" && !p.graph_id) {
          await handleBuild(p.project_id);
        } else if (p.status === "graph_building" && p.graph_build_task_id) {
          await pollBuildTask(p.project_id, p.graph_build_task_id);
        } else if (p.status === "graph_completed") {
          setBuildState("done");
          await loadGraph(p.project_id);
          appendLog("success", t("workspace.log.graphLoadedSuccess"));
        } else if (p.status === "failed") {
          failBuild(p.error || t("workspace.log.projectBuildFailed"));
        }
      } catch (error) {
        if (!mountedRef.current) return;
        setProject(null);
        appendLog("warn", errorMessage(error, t("workspace.log.loadFailed")));
      }
    };

    if (initialProjectId === "new") {
      void handleNewProject();
    } else {
      void loadExistingProject(initialProjectId);
    }
  }, [
    appendLog,
    applyProject,
    clearPendingUpload,
    failBuild,
    getPendingUpload,
    handleBuild,
    initialProjectId,
    loadGraph,
    pollBuildTask,
    router,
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
    await loadGraph(activeProjectId, true);
  }, [currentId, loadGraph, project?.project_id]);

  // While the graph builds, show entities as Zep extracts them. Silent: no
  // log line per refresh, and a failed read keeps the graph already shown.
  useEffect(() => {
    const activeProjectId = project?.project_id || currentId;
    if (buildState !== "building" || !activeProjectId || activeProjectId === "new") return;
    const timer = setInterval(async () => {
      try {
        const g = await getGraphData(activeProjectId, true);
        if (mountedRef.current && g.node_count > 0) setGraphData(mapGraphData(g));
      } catch {
        /* graph not readable yet */
      }
    }, 10000);
    return () => clearInterval(timer);
  }, [buildState, currentId, project?.project_id]);

  async function handleProceed() {
    const id = project?.project_id || currentId;
    if (!id || id === "new" || proceeding) return;
    setProceeding(true);
    appendLog("info", t("workspace.log.proceeding"));
    try {
      // Resume the project's usable session; create one only when none is left.
      const sim = await openSimulation(id, project?.graph_id ?? null);
      router.push(`/simulation/${sim.simulation_id}`);
    } catch (error) {
      const msg = errorMessage(error, t("workspace.toast.proceedFailed"));
      toast.error(msg);
      appendLog("warn", msg);
      setProceeding(false);
    }
  }

  const emptyHint = canBuild
    ? t("workspace.emptyHintCanBuild")
    : t("workspace.emptyHintCannot");

  return (
    <WorkspaceLayout
      graph={graphData ?? EMPTY_GRAPH}
      legendTypes={entityTypes}
      colorForType={colorFn}
      onRefreshGraph={refreshGraph}
      graphEmptyHint={emptyHint}
      graphLoading={isGeneratingOntology || buildState === "building"}
      graphLiveHint={buildState === "building" ? t("graphPanel.liveBuilding") : undefined}
      logs={logs}
      onClearLogs={() => setLogs([])}
      liveStatus={liveStatus}
      rightPanel={
        <KnowledgeBasePanel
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
          proceeding={proceeding}
        />
      }
    />
  );
}
