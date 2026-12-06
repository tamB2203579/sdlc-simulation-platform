"use client";

/** Setup & Review workspace: loads the project graph, starts async preparation and polls until `ready`. */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";
import { useRouter } from "next/navigation";
import { ApiError } from "@/api/client";
import {
  addCustomPersona,
  getSimulation,
  prepareSimulation,
  getProfilesRealtime,
  getConfigRealtime,
  updateConfig,
  type AgentProfile,
  type RoundLimits,
  type SimulationConfig,
  type SimulationStatus,
} from "@/api/simulation";
import { getProject } from "@/api/projects";
import { getGraphData } from "@/api/graph";
import { colorForType, type GraphData } from "@/components/graph";
import { WorkspaceLayout } from "@/components/common/workspace-layout";
import { type LogLine } from "@/components/common/system-dashboard";
import { SetupPanel } from "@/components/step2/setup-panel";
import type { Draft, Phase } from "@/components/step2/types";
import { entityTypeNames, mapGraphData } from "@/lib/graph-data";
import type { Project } from "@/lib/types";
import { useT } from "@/lib/i18n";


const EMPTY_GRAPH: GraphData = { nodes: [], links: [] };
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

const errorMessage = (error: unknown, fallback: string) =>
  error instanceof ApiError ? error.message : fallback;

function statusToPhase(status: SimulationStatus): Phase {
  if (status === "failed") return "failed";
  if (status === "ready" || status === "running" || status === "completed" || status === "stopped")
    return "ready";
  return "preparing";
}

export function Step2Workspace({
  simulationId: simId,
  projectId: initialProjectId,
}: {
  /** Session to render — the URL segment, e.g. `sim_ab12cd34ef56`. */
  simulationId: string;
  /** Project that owns the session; resolved from the session when omitted. */
  projectId?: string;
}) {
  const router = useRouter();
  const { t } = useT();
  // Resolved from the session on mount so the URL can carry only the session id.
  const [projectId, setProjectId] = useState(initialProjectId ?? "");
  const [phase, setPhase] = useState<Phase>("creating");
  const [stage, setStage] = useState<string | null>(null);
  const [simStatus, setSimStatus] = useState<SimulationStatus | null>(null);
  const [profiles, setProfiles] = useState<AgentProfile[]>([]);
  const [config, setConfig] = useState<SimulationConfig | null>(null);
  const [roundLimits, setRoundLimits] = useState<RoundLimits | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [saving, setSaving] = useState(false);
  const [logs, setLogs] = useState<LogLine[]>([]);
  // Graph (left panel) state.
  const [project, setProject] = useState<Project | null>(null);
  const [graphData, setGraphData] = useState<GraphData | null>(null);
  const initRef = useRef(false);
  const mountedRef = useRef(true);
  const draftInitRef = useRef(false);
  const lastStageRef = useRef<string | null>(null);
  const lastCountRef = useRef(0);
  
  const appendLog = useCallback((level: LogLine["level"], message: string) => {
    setLogs((prev) => [
      ...prev,
      {
        id: `l${prev.length + 1}`,
        time: new Date().toLocaleTimeString("en-GB", { hour12: false }),
        level,
        message,
      },
    ]);
  }, []);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  // Load the project + its prior knowledge graph for the left panel.
  useEffect(() => {
    let active = true;
    if (!projectId) return;
    (async () => {
      try {
        const p = await getProject(projectId);
        if (active) setProject(p);
      } catch {
        /* ignore — graph panel shows an empty hint */
      }
      try {
        const g = await getGraphData(projectId);
        if (active) setGraphData(mapGraphData(g));
      } catch {
        if (active) setGraphData(EMPTY_GRAPH);
      }
    })();
    return () => {
      active = false;
    };
  }, [projectId]);

  const entityTypes = useMemo(() => entityTypeNames(project), [project]);
  const colorFn = useMemo(() => colorForType(entityTypes), [entityTypes]);
  const refreshGraph = useCallback(async () => {
    if (!projectId) return;
    try {
      const g = await getGraphData(projectId, true);
      if (mountedRef.current) setGraphData(mapGraphData(g));
    } catch {
      /* ignore */
    }
  }, [projectId]);

  // Seed the editable draft from the generated config, once.
  useEffect(() => {
    if (draftInitRef.current || !config || !roundLimits) return;
    draftInitRef.current = true;
    setDraft({
      recommendedRounds: Math.min(
        roundLimits.max,
        Math.max(roundLimits.min, config.round_config?.recommended_rounds ?? roundLimits.min),
      ),
      convergenceRounds: config.round_config?.convergence_rounds ?? 2,
      convergenceEpsilon: config.round_config?.convergence_epsilon ?? 0.05,
      extraRounds: config.round_config?.extra_rounds ?? 3,
      narrative: config.event_config?.narrative_direction ?? "",
      hotTopics: config.event_config?.hot_topics ?? [],
      posts: (config.event_config?.initial_posts ?? []).map((p) => ({
        post_id: p.post_id,
        content: p.content,
        poster_agent_id: p.poster_agent_id,
      })),
    });
  }, [config, roundLimits]);

  const poll = useCallback(async (id: string) => {
    for (;;) {
      if (!mountedRef.current) return;
      const [pr, cr] = await Promise.allSettled([
        getProfilesRealtime(id),
        getConfigRealtime(id),
      ]);
      if (!mountedRef.current) return;
      let status: SimulationStatus | null = null;
      let failure: string | null = null;
      if (pr.status === "fulfilled") {
        setProfiles(pr.value.profiles);
        setStage(pr.value.generation_stage);
        status = pr.value.status;
        const count = pr.value.profiles.length;
        if (count > lastCountRef.current) {
          lastCountRef.current = count;
          appendLog("info", t("step2.log.personas", { n: count }));
        }
        const stg = pr.value.generation_stage;
        if (stg && stg !== lastStageRef.current) {
          lastStageRef.current = stg;
          if (stg === "generating_config") appendLog("info", t("step2.log.config"));
        }
      }
      if (cr.status === "fulfilled") {
        setRoundLimits(cr.value.round_limits);
        if (cr.value.config) setConfig(cr.value.config);
        status = cr.value.status;
        failure = cr.value.error || null;
      }
      if (status) setSimStatus(status);
      if (status === "failed") {
        setPhase("failed");
        appendLog("warn", t("step2.log.failed"));
        if (failure) appendLog("warn", failure);
        return;
      }
      if (status && statusToPhase(status) === "ready" && cr.status === "fulfilled" && cr.value.config) {
        setPhase("ready");
        appendLog("success", t("step2.log.ready"));
        return;
      }
      // Back off while the tab is hidden so a backgrounded setup screen stops hammering the API.
      await sleep(typeof document !== "undefined" && document.hidden ? 5000 : 1300);
    }
  }, [appendLog, t]);

  // One-time: resolve the session (project + status), then prepare and poll it.
  useEffect(() => {
    if (initRef.current) return;
    initRef.current = true;
    (async () => {
      try {
        const sim = await getSimulation(simId);
        if (!mountedRef.current) return;
        setProjectId(sim.project_id);
        appendLog("info", t("step2.log.created", { id: sim.simulation_id }));
        if (sim.status === "failed") {
          setPhase("failed");
          appendLog("warn", sim.error || t("step2.toast.prepareFailed"));
          return;
        }
        // Reopening an already-prepared session resumes at the review stage.
        if (sim.has_config && sim.has_profiles) {
          appendLog("info", t("step2.log.preparing"));
        } else {
          setPhase("preparing");
          appendLog("info", t("step2.log.preparing"));
          await prepareSimulation(simId);
        }
        await poll(simId);
      } catch (error) {
        if (!mountedRef.current) return;
        setPhase("failed");
        // Raw provider errors go to the system dashboard only; the UI shows a generic message.
        appendLog("warn", errorMessage(error, t("step2.toast.prepareFailed")));
        toast.error(t("step2.toast.prepareFailed"));
      }
    })();
  }, [appendLog, poll, simId, t]);

  const rounds = draft?.recommendedRounds ?? config?.round_config?.recommended_rounds ?? 0;
  // The system's original estimate; the slider shows "(recommended)" while on it.
  const recommended = config?.round_config?.recommended_rounds ?? null;

  const saveDraft = useCallback(async () => {
    if (!simId || !draft) return null;
    const topics = draft.hotTopics.map((s) => s.trim()).filter(Boolean);
    const updated = await updateConfig(simId, {
      round_config: {
        recommended_rounds: draft.recommendedRounds,
        convergence_rounds: draft.convergenceRounds,
        convergence_epsilon: draft.convergenceEpsilon,
        extra_rounds: draft.extraRounds,
      },
      event_config: {
        narrative_direction: draft.narrative,
        hot_topics: topics,
        initial_posts: (config?.event_config?.initial_posts ?? []).map((p) => {
          const edit = draft.posts.find((d) => d.post_id === p.post_id);
          return edit ? { ...p, content: edit.content } : p;
        }),
      },
    });
    setConfig(updated);
    return updated;
  }, [config, draft, simId]);

  const handleStart = useCallback(async () => {
    if (!simId) return;
    setSaving(true);
    try {
      // Persist edited seed script & round count before entering the meeting room.
      await saveDraft();
      appendLog("info", t("step2.log.starting"));
      toast.success(t("step2.toast.starting"));
      // The meeting workspace starts the simulation when it mounts.
      router.push(`/simulation/${simId}/start`);
    } catch (error) {
      toast.error(t("step2.toast.startFailed"));
      appendLog("warn", errorMessage(error, t("step2.toast.startFailed")));
    } finally {
      setSaving(false);
    }
  }, [appendLog, router, saveDraft, simId, t]);

  return (
    <WorkspaceLayout
      graph={graphData ?? EMPTY_GRAPH}
      legendTypes={entityTypes}
      colorForType={colorFn}
      onRefreshGraph={refreshGraph}
      graphEmptyHint={t("step2.graphHint")}
      graphLoading={graphData === null}
      logs={logs}
      onClearLogs={() => setLogs([])}
      rightPanel={
        <SetupPanel
          phase={phase}
          stage={stage}
          profiles={profiles}
          draft={draft}
          setDraft={setDraft}
          saving={saving}
          rounds={rounds}
          roundLimits={roundLimits}
          recommended={recommended}
          projectId={projectId}
          onStart={handleStart}
          canAddPersona={simStatus === "ready" || (simStatus === "preparing" && stage === "generating_config")}
          onAddPersona={async (input) => {
            const profile = await addCustomPersona(simId, input);
            setProfiles((prev) => [...prev, profile]);
            appendLog("success", t("step2.log.personaAdded", { name: profile.name }));
          }}
        />
      }
    />
  );
}
