"use client";

/** Meeting workspace: live graph on the left, meeting timeline and console on the right. */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { ApiError } from "@/api/client";
import { API_BASE_URL } from "@/lib/constants";
import { useRouter } from "next/navigation";
import { ArrowLeftIcon, ArrowRightIcon, FastForwardIcon } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";

import {
  closeSimulationEnv,
  getConfigRealtime,
  getEnvStatus,
  getProfilesRealtime,
  getSimulation,
  startSimulation,
  stopSimulation,
  getRunStatus,
  getTranscript,
  type RunState,
  type Utterance,
} from "@/api/simulation";
import { getProject } from "@/api/projects";
import { getGraphData } from "@/api/graph";
import { colorForType, type GraphData } from "@/components/graph";
import { NewSimulationDialog } from "@/components/common/new-simulation-dialog";
import { WorkspaceLayout } from "@/components/common/workspace-layout";
import {
  PhaseHeaderCard,
  PhaseStatusBadge,
  type PhaseStepStatus,
} from "@/components/common/phase-stepper";
import { type LogLine } from "@/components/common/system-dashboard";
import { MeetingTimelineCard } from "@/components/step3/meeting-timeline-card";
import {
  EMPTY_MEETING_STATS,
  type MeetingPhase,
  type MeetingStats,
  type MeetingUtterance,
  type SrsActionType,
} from "@/components/step3/types";
import { entityTypeNames, mapGraphData } from "@/lib/graph-data";
import type { Project } from "@/lib/types";
import { useT } from "@/lib/i18n";

const EMPTY_GRAPH: GraphData = { nodes: [], links: [] };

/** Consecutive connection failures before the lost connection is shown. */
const POLL_FAILURE_LIMIT = 3;

const MEETING_PHASES: readonly MeetingPhase[] = [
  "customer",
  "ba",
  "domain_expert",
  "closing",
  "closing_review",
  "graph_ingestion",
  "normalizing",
];

/** Map a backend run phase onto a timeline phase; before the first turn that is the Customer's. */
function toMeetingPhase(raw: string | null | undefined): MeetingPhase {
  return MEETING_PHASES.find((phase) => phase === raw) ?? "customer";
}

/** The speaking turn of one utterance, from who spoke and whether the closing had begun. */
function utterancePhase(role: string | null | undefined, closing?: boolean, phase?: string): MeetingPhase {
  const recorded = MEETING_PHASES.find((entry) => entry === phase);
  if (recorded) return recorded;
  const speaker = role?.toLowerCase().replace(/[\s-]+/g, "_");
  if (closing) return speaker === "customer" ? "closing_review" : "closing";
  if (speaker === "ba" || speaker === "business_analyst") return "ba";
  return speaker === "domain_expert" ? "domain_expert" : "customer";
}

function mapUtteranceToMeeting(
  u: Utterance,
  roundNum: number,
  phase: MeetingPhase,
): MeetingUtterance {
  const roleName = u.role === "BA" ? "Business Analyst" : (u.role || "Participant");
  const srsAction = (u.action as SrsActionType) || "elaborate_detail";

  return {
    id: `utt-${u.rowid}`,
    round_num: roundNum,
    turn_num: Math.max(1, u.rowid - 3),
    phase,
    agent_id: u.agent_id,
    agent_name: u.speaker || `Agent ${u.agent_id}`,
    agent_role: roleName,
    action: srsAction,
    post_id: u.post_id ?? undefined,
    target_req_label: u.post_id ? `Req-${u.post_id}` : undefined,
    content: u.content,
    evidence: u.evidence || undefined,
    evidence_verified: u.evidence_verified ?? undefined,
    // Logged time; blank when missing, since load time would pass for when the agent spoke.
    timestamp: u.timestamp ?? "",
  };
}

export function Step3Workspace({
  simulationId: simId,
  projectId: initialProjectId,
}: {
  simulationId: string;
  projectId?: string;
}) {
  const { t } = useT();
  const router = useRouter();
  const [projectId, setProjectId] = useState(initialProjectId ?? "");
  const [project, setProject] = useState<Project | null>(null);
  const [graphData, setGraphData] = useState<GraphData | null>(null);
  const [logs, setLogs] = useState<LogLine[]>([]);

  // Real-time meeting state
  const [stats, setStats] = useState<MeetingStats>(EMPTY_MEETING_STATS);
  const [utterances, setUtterances] = useState<MeetingUtterance[]>([]);
  const [isActionLoading, setIsActionLoading] = useState(false);

  const mountedRef = useRef(true);
  const startAttemptedRef = useRef(false);
  // Polling starts once the mount has started or joined a run, so it never reads a previous run's end.
  const [pollActive, setPollActive] = useState(false);
  /** Bumped by a re-run so polling starts again after the previous run ended it. */
  const [pollRun, setPollRun] = useState(0);
  /** The run ended early, so the user may run the meeting again. */
  const [rerunnable, setRerunnable] = useState(false);
  /** The meeting ended (completed or stopped), so a new simulation can continue it. */
  const [ended, setEnded] = useState(false);
  const [continuing, setContinuing] = useState(false);
  // What the graph memory could not ingest by the end of the run (from run-status).
  const [graphGap, setGraphGap] = useState<{ pending: number; failed: number } | null>(null);
  const lastRowidRef = useRef(0);
  const lastRoundRef = useRef(0);
  const lastPhaseRef = useRef<string | null>(null);
  const lastConsensusRef = useRef<number>(-1);
  const lastStatusRef = useRef<string | null>(null);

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

  useEffect(() => {
    if (projectId || !simId) return;
    (async () => {
      try {
        const state = await getSimulation(simId);
        if (mountedRef.current && state.project_id) {
          setProjectId(state.project_id);
        }
      } catch {
        /* fallback handled in mount effect */
      }
    })();
  }, [projectId, simId]);

  useEffect(() => {
    if (!projectId) return;
    (async () => {
      try {
        const p = await getProject(projectId);
        if (mountedRef.current) setProject(p);
      } catch {
        /* ignore */
      }

      try {
        const g = await getGraphData(projectId);
        if (mountedRef.current) {
          setGraphData(mapGraphData(g));
          appendLog(
            "info",
            t("workspace.log.graphLoaded", {
              nodes: g.node_count,
              edges: g.edge_count,
            }),
          );
        }
      } catch {
        // Loaded but unreadable: show the empty state, not an endless spinner.
        if (mountedRef.current) setGraphData(EMPTY_GRAPH);
      }
    })();
  }, [appendLog, projectId, t]);

  const refreshGraph = useCallback(async (fresh = false) => {
    if (!projectId) return;
    try {
      const g = await getGraphData(projectId, fresh);
      if (!mountedRef.current) return;
      setGraphData(mapGraphData(g));
    } catch {
      /* keep current graph on failure */
    }
  }, [projectId]);

  useEffect(() => {
    if (!simId || startAttemptedRef.current) return;
    startAttemptedRef.current = true;

    // Preload round-0 seed posts from the config so the timeline renders while OASIS starts.
    (async () => {
      try {
        const [cfgRes, profRes] = await Promise.all([
          getConfigRealtime(simId).catch(() => null),
          getProfilesRealtime(simId).catch(() => null),
        ]);
        if (!mountedRef.current || lastRowidRef.current > 0) return;
        const seeds = cfgRes?.config?.event_config?.initial_posts ?? [];
        const profiles = profRes?.profiles ?? [];
        const recommendedRounds = cfgRes?.config?.round_config?.recommended_rounds ?? 0;
        if (seeds.length > 0) {
          const seedUtterances: MeetingUtterance[] = seeds
            .filter((s) => s.content?.trim())
            .map((seed, idx) => {
              const profile = profiles.find((p) => p.agent_id === seed.poster_agent_id);
              const rawRole = profile?.role || seed.poster_type || "Customer";
              const roleName = rawRole === "BA" ? "Business Analyst" : rawRole;
              return {
                id: `seed-${idx + 1}`,
                round_num: 0,
                turn_num: idx + 1,
                phase: utterancePhase(rawRole),
                agent_id: seed.poster_agent_id ?? 0,
                agent_name: profile?.name || roleName,
                agent_role: roleName,
                action: "propose_requirement",
                post_id: idx + 1,
                target_req_label: `Req-${idx + 1}`,
                content: seed.content.trim(),
                timestamp: cfgRes?.config?.generated_at ?? "",
              };
            });
          if (seedUtterances.length > 0) {
            setUtterances((prev) => (prev.length === 0 ? seedUtterances : prev));
            setStats((prev) => ({
              ...prev,
              total_rounds: prev.total_rounds || recommendedRounds,
              recommended_rounds: prev.recommended_rounds || recommendedRounds,
              requirements_count: prev.requirements_count || seedUtterances.length,
              active_speakers_count: prev.active_speakers_count || profiles.length || 3,
            }));
          }
        }
      } catch {
        /* non-blocking optimistic preload */
      }
    })();

    (async () => {
      try {
        appendLog("info", t("step3.logs.connected", { id: simId }));
        const simState = await getSimulation(simId);
        if (simState.project_id && !projectId) {
          setProjectId(simState.project_id);
        }

        if (simState.status === "running") {
          // A meeting left running across a backend restart is followed, never restarted.
          const run = await getRunStatus(simId).catch(() => null);
          if (run) {
            setStats((prev) => ({
              ...prev,
              status: run.status,
              stage: run.stage,
              is_running: run.status === "starting" || run.status === "running",
              current_speaker: run.speaker,
              raw_phase: run.phase,
              is_starting: run.status === "starting",
            }));
          }
          appendLog("info", "Attached to live ongoing meeting simulation.");
        } else if (simState.status === "stopped" || simState.status === "failed") {
          // An ended run keeps its transcript; running it again is the user's decision.
          setRerunnable(true);
          setEnded(simState.status === "stopped");
          appendLog("info", t("step3.logs.rerunAvailable"));
        } else if (simState.status === "ready") {
          appendLog("info", "Step 3 mounted: Starting OASIS multi-agent meeting simulation...");
          setStats((prev) => ({ ...prev, is_running: true, is_starting: true }));
          try {
            await startSimulation(simId);
            appendLog("success", "OASIS negotiation active.");
          } catch (startErr) {
            const startMsg = startErr instanceof Error ? startErr.message : String(startErr);
            setStats((prev) => ({ ...prev, is_running: false, is_starting: false }));
            toast.error(t("step3.toast.startFailed"));
            appendLog("warn", "Start simulation failed: " + startMsg);
          }
        } else if (simState.status === "completed") {
          setEnded(true);
          appendLog("success", "Meeting deliberation completed. Ready for SRS synthesis.");
        } else if (simState.status === "preparing") {
          appendLog("info", t("step3.logs.configPreparing"));
        }
      } catch (err) {
        const errorMsg = err instanceof Error ? err.message : String(err);
        toast.error(t("step3.toast.backendUnreachable", { url: API_BASE_URL }));
        appendLog("warn", "Backend connection failed: " + errorMsg);
      } finally {
        if (mountedRef.current) setPollActive(true);
      }
    })();
  }, [appendLog, projectId, simId, t]);

  // Polling stops once the run ends, after reading the transcript's final tail.
  useEffect(() => {
    if (!simId || !pollActive) return;
    let timer: NodeJS.Timeout;
    let finished = false;
    let cancelled = false;
    let failures = 0;

    const poll = async () => {
      if (!mountedRef.current || cancelled) return;
      try {
        const run: RunState = await getRunStatus(simId);
        if (mountedRef.current && run) {
          const currentPhase = toMeetingPhase(run.phase);

          const currentConsensus = run.consensus_index ?? (
            run.requirements > 0 ? Number((run.confirmed / run.requirements).toFixed(2)) : 0
          );

          const isRunningOrStarting =
            run.status === "starting" || run.status === "running";

          setStats((prev) => ({
            ...prev,
            total_rounds: run.total_rounds || prev.total_rounds,
            current_round: run.current_round ?? prev.current_round,
            completed_rounds: run.completed_rounds ?? (
              run.metrics_history?.at(-1)?.round ?? (run.status === "completed" ? run.current_round : 0)
            ),
            recommended_rounds: run.recommended_rounds || prev.recommended_rounds || run.total_rounds,
            round_limit: run.round_limit || run.total_rounds,
            status: run.status,
            stage: run.stage,
            open_work: run.open_work,
            normalization_error: run.normalization_error,
            phase: currentPhase,
            total_acts: run.utterance_count || prev.total_acts,
            requirements_count: run.requirements ?? prev.requirements_count,
            specifications_count: run.specified ?? prev.specifications_count,
            active_speakers_count: run.agent_count || prev.active_speakers_count,
            is_running: isRunningOrStarting,
            consensus_index: currentConsensus,
            open_item_count: run.open_item_count,
            current_speaker: run.speaker,
            raw_phase: run.phase,
            is_starting: run.status === "starting",
            end_reason: run.end_reason,
            metrics_history: run.metrics_history ?? prev.metrics_history,
          }));

          // Stream logs on key events
          if (run.status !== lastStatusRef.current) {
            lastStatusRef.current = run.status;
            if (run.status === "completed") {
              appendLog("success", "Meeting simulation completed. Review open decisions in the SRS workspace.");
            } else if (run.status === "stopped") {
              appendLog("warn", "Meeting stopped.");
            } else if (run.status === "failed") {
              toast.error(t("step3.toast.meetingFailed"));
              appendLog("warn", "Meeting failed: " + (run.error || "unknown error"));
            }
          }
          finished = run.status === "completed" || run.status === "stopped" || run.status === "failed";
          if (finished) {
            setRerunnable(run.status === "stopped" || run.status === "failed");
            setEnded(run.status === "completed" || run.status === "stopped");
            setGraphGap({ pending: run.graph_pending_episodes ?? 0, failed: run.graph_failed_batches ?? 0 });
            refreshGraph(true);
          }

          if (run.current_round && run.current_round !== lastRoundRef.current) {
            lastRoundRef.current = run.current_round;
            appendLog("info", `Round ${run.current_round} deliberation started.`);
            refreshGraph();
          }

          if (run.phase && run.phase !== lastPhaseRef.current) {
            lastPhaseRef.current = run.phase;
            appendLog("info", `Meeting phase transitioned to: ${run.phase}`);
          }

          if (currentConsensus !== lastConsensusRef.current && run.requirements > 0) {
            lastConsensusRef.current = currentConsensus;
            appendLog(
              "info",
              `Agent-reviewed threads: ${Math.round(currentConsensus * 100)}% (${run.confirmed}/${run.requirements}).`,
            );
          }
        }

        const page = await getTranscript(simId, lastRowidRef.current);
        if (mountedRef.current && page?.utterances?.length > 0) {
          lastRowidRef.current = page.next_rowid;
          // Use each utterance's own round so a reload rebuilds every round; older runs fall back to the live round.
          const newMeetingUtterances = page.utterances.map((u) =>
            mapUtteranceToMeeting(
              u,
              u.round ?? (lastRoundRef.current || 1),
              utterancePhase(u.role, u.closing, u.phase),
            ),
          );

          setUtterances((prev) => {
            const realPrev = prev.filter((item) => !item.id.startsWith("seed-"));
            const existingIds = new Set(realPrev.map((item) => item.id));
            const fresh = newMeetingUtterances.filter((item) => !existingIds.has(item.id));
            return [...realPrev, ...fresh];
          });

          const latest = page.utterances[page.utterances.length - 1];
          appendLog(
            "info",
            `${latest.speaker} (${latest.role}): ${latest.action} on ${latest.post_id ? `#Req-${latest.post_id}` : "topic"}`,
          );
        }
        if (failures >= POLL_FAILURE_LIMIT) appendLog("success", t("step3.logs.reconnected"));
        failures = 0;
      } catch (err) {
        // Only a lost connection counts: a 404 just means the run has not started yet.
        if (err instanceof ApiError && (err.status === 0 || err.status >= 500)) {
          failures += 1;
          if (failures === POLL_FAILURE_LIMIT) {
            appendLog("warn", t("step3.logs.connectionLost"));
            toast.error(t("step3.toast.backendUnreachable", { url: API_BASE_URL }));
          }
        }
      } finally {
        if (mountedRef.current && !finished && !cancelled) {
          timer = setTimeout(poll, 2500);
        }
      }
    };

    poll();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [appendLog, pollActive, pollRun, refreshGraph, simId, t]);

  const meetingActive = stats.is_running;
  const refreshGraphRef = useRef(refreshGraph);
  useEffect(() => {
    refreshGraphRef.current = refreshGraph;
  }, [refreshGraph]);
  useEffect(() => {
    if (!meetingActive) return;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- a log line, not state the render depends on.
    appendLog("info", "Real-time graph refresh enabled (every 30s).");
    const graphTimer = setInterval(() => {
      if (mountedRef.current) refreshGraphRef.current();
    }, 30000);
    return () => {
      clearInterval(graphTimer);
      if (mountedRef.current) appendLog("info", "Real-time graph refresh stopped.");
    };
  }, [appendLog, meetingActive]);

  const handleStop = useCallback(async () => {
    if (!simId) return;
    setIsActionLoading(true);
    try {
      await stopSimulation(simId);
      toast.warning("Stopping meeting simulation...");
      appendLog("warn", "Emergency stop triggered. Meeting is terminating.");
    } catch {
      toast.error("Failed to stop simulation.");
    } finally {
      setIsActionLoading(false);
    }
  }, [appendLog, simId]);

  // Running again replaces the previous transcript, so it always asks first.
  const handleRerun = useCallback(async () => {
    if (!simId || !window.confirm(t("step3.controls.rerunConfirm"))) return;
    setIsActionLoading(true);
    try {
      await startSimulation(simId);
      lastRowidRef.current = 0;
      lastRoundRef.current = 0;
      lastPhaseRef.current = null;
      lastConsensusRef.current = -1;
      lastStatusRef.current = null;
      setRerunnable(false);
      setEnded(false);
      setUtterances([]);
      setGraphGap(null);
      setStats({ ...EMPTY_MEETING_STATS, is_running: true, is_starting: true });
      setPollRun((run) => run + 1);
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      toast.error(t("step3.toast.startFailed"));
      appendLog("warn", "Start simulation failed: " + message);
    } finally {
      setIsActionLoading(false);
    }
  }, [appendLog, simId, t]);

  // Leaving this workspace closes the environment a finished meeting kept open
  const closeOpenEnv = useCallback(async () => {
    if (!simId) return;
    try {
      const env = await getEnvStatus(simId);
      if (!env.env_alive) return;
      appendLog("info", "Closing the OASIS meeting environment...");
      try {
        await closeSimulationEnv(simId, 10);
        appendLog("success", "OASIS meeting environment closed.");
      } catch {
        appendLog("warn", "Could not close the environment; stopping its process instead.");
        try {
          await stopSimulation(simId);
          appendLog("warn", "Meeting process stopped.");
        } catch (err) {
          appendLog("warn", "Force stop failed: " + (err instanceof Error ? err.message : String(err)));
        }
      }
    } catch (err) {
      appendLog("warn", "Could not check the environment status: " + (err instanceof Error ? err.message : String(err)));
    }
  }, [appendLog, simId]);

  const handleBack = useCallback(async () => {
    setIsActionLoading(true);
    await closeOpenEnv();
    router.push(`/simulation/${simId}`);
  }, [closeOpenEnv, router, simId]);

  const handleNextStep = useCallback(async () => {
    setIsActionLoading(true);
    await closeOpenEnv();
    router.push(`/simulation/${simId}/report`);
  }, [closeOpenEnv, router, simId]);

  const entityTypes = useMemo(() => entityTypeNames(project), [project]);
  const colorFn = useMemo(() => colorForType(entityTypes), [entityTypes]);

  const currentStatusBadge: PhaseStepStatus =
    stats.status === "completed" ? "completed"
      : stats.status === "failed" ? "failed"
      : stats.is_running ? "in_progress"
      : "pending";

  return (
    <>
    <WorkspaceLayout
      graph={graphData ?? EMPTY_GRAPH}
      legendTypes={entityTypes}
      colorForType={colorFn}
      onRefreshGraph={() => refreshGraph(true)}
      graphLiveHint={stats.is_running ? t("graphPanel.liveMeeting") : undefined}
      graphLiveDoneHint={
        graphGap?.pending
          ? t("graphPanel.liveDone")
          : graphGap?.failed
            ? t("graphPanel.liveFailed", { n: graphGap.failed })
            : undefined
      }
      graphLoading={graphData === null}
      graphEmptyHint={graphData === null ? t("step3.graphLoading") : t("graphPanel.emptyDefault")}
      topbarActions={
        <>
          <Button
            variant="outline"
            size="sm"
            onClick={handleBack}
            disabled={isActionLoading}
            title={t("step3.controls.back")}
          >
            <ArrowLeftIcon aria-hidden />
            {t("step3.controls.back")}
          </Button>
          {ended && projectId && (
            <Button
              variant="outline"
              size="sm"
              onClick={() => setContinuing(true)}
              disabled={isActionLoading}
              title={t("history.continueSimulation")}
            >
              <FastForwardIcon aria-hidden />
              {t("history.continueSimulation")}
            </Button>
          )}
          <Button
            size="sm"
            onClick={handleNextStep}
            disabled={isActionLoading || stats.is_running}
            title={t("step3.controls.synthesizeSrs")}
            className="font-semibold"
          >
            {t("step3.controls.synthesizeSrs")}
            <ArrowRightIcon aria-hidden />
          </Button>
        </>
      }
      rightPanel={
        <div className="space-y-4">
          <PhaseHeaderCard
            label={t("step3.phaseLabel")}
            title={t("step3.title")}
            badge={
              <PhaseStatusBadge
                status={currentStatusBadge}
                label={stats.status === "stopped" ? t("step3.endReason.stopped") : undefined}
              />
            }
          />
          <MeetingTimelineCard
            simulationId={simId}
            initialStats={stats}
            initialUtterances={utterances}
            onStop={handleStop}
            onRerun={rerunnable ? handleRerun : undefined}
            isActionLoading={isActionLoading}
          />
        </div>
      }
      logs={logs}
      onClearLogs={() => setLogs([])}
      initialView="split"
    />
    {continuing && (
      <NewSimulationDialog projectId={projectId} continueFrom={simId} onClose={() => setContinuing(false)} />
    )}
    </>
  );
}
