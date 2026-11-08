/**
 * Simulation session endpoints (setup & review).
 *
 *   POST /api/simulation/create                      → create a session
 *   GET  /api/simulation/:id                         → session state
 *   POST /api/simulation/prepare                     → async personalize + config
 *   POST /api/simulation/prepare/status              → poll prepare progress
 *   GET  /api/simulation/:id/profiles[/realtime]     → generated personas
 *   GET  /api/simulation/:id/config[/realtime]       → generated config
 *   PUT  /api/simulation/:id/config                  → save config edits
 *   POST /api/simulation/start                        → start the meeting run
 *   POST /api/simulation/stop                         → stop after the current turn
 *   POST /api/simulation/env-status                   → is the finished meeting's environment open
 *   POST /api/simulation/close-env                    → close that environment
 *   GET  /api/simulation/:id/run-status               → run progress (polling)
 *   GET  /api/simulation/:id/run-status/detail        → meeting utterances
 * All wrap the backend's { success, data } envelope.
 */

import { apiData } from "@/api/client";

export type SimulationStatus =
  | "created"
  | "preparing"
  | "ready"
  | "running"
  | "completed"
  | "stopped"
  | "failed";

export interface SimulationState {
  simulation_id: string;
  project_id: string;
  graph_id: string | null;
  status: SimulationStatus;
  profiles_generated: boolean;
  config_generated: boolean;
  generation_stage: string | null;
  prepare_task_id: string | null;
  error: string | null;
  has_config?: boolean;
  has_profiles?: boolean;
  created_at?: string;
  updated_at?: string;
}

export interface AgentProfile {
  agent_id: number;
  role: string;
  name: string;
  bio?: string;
  persona?: string;
  goals?: string[];
  system_prompt?: string;
  preferred_actions?: string[];
}

export interface SeedPost {
  post_id: string;
  content: string;
  poster_type: string;
  poster_agent_id: number;
}

export interface RoundConfig {
  /** Upper bound: the meeting may stop earlier once it converges. */
  recommended_rounds: number;
  complexity?: string;
  reasoning?: string;
  /** Quiet rounds in a row that count as converged (k). */
  convergence_rounds?: number;
  /** Rate gain per round below which a round counts as quiet (ε, 0..0.5). */
  convergence_epsilon?: number;
  /** Rounds that may run past recommended_rounds while the meeting still progresses. */
  extra_rounds?: number;
}

export interface EventConfig {
  initial_posts: SeedPost[];
  hot_topics: string[];
  narrative_direction: string;
}

export interface SimulationConfig {
  simulation_id: string;
  project_id: string;
  graph_id?: string | null;
  simulation_requirement?: string;
  round_config: RoundConfig;
  event_config: EventConfig;
  generated_at?: string;
  updated_at?: string;
  generation_reasoning?: string;
}

export interface ProfilesRealtime {
  simulation_id: string;
  status: SimulationStatus;
  generation_stage: string | null;
  profiles_generated: boolean;
  is_generating: boolean;
  error: string | null;
  profiles: AgentProfile[];
  count: number;
}

export interface ConfigRealtime {
  simulation_id: string;
  file_exists: boolean;
  is_generating: boolean;
  status: SimulationStatus;
  generation_stage: string | null;
  profiles_generated: boolean;
  config_generated: boolean;
  error: string | null;
  config: SimulationConfig | null;
}

export interface PrepareResponse {
  simulation_id: string;
  task_id: string | null;
  already_prepared: boolean;
  status: string;
}

/** All persisted sessions, newest first — used to resume one instead of creating duplicates. */
export function listSimulations(): Promise<SimulationState[]> {
  return apiData<SimulationState[]>("/api/simulation/list");
}

export function createSimulation(
  projectId: string,
  graphId?: string | null,
): Promise<SimulationState> {
  return apiData<SimulationState>("/api/simulation/create", {
    method: "POST",
    json: { project_id: projectId, graph_id: graphId ?? undefined },
  });
}

export function getSimulation(simId: string): Promise<SimulationState> {
  return apiData<SimulationState>(`/api/simulation/${simId}`);
}

export function prepareSimulation(simId: string): Promise<PrepareResponse> {
  return apiData<PrepareResponse>("/api/simulation/prepare", {
    method: "POST",
    json: { simulation_id: simId },
  });
}

export function getProfilesRealtime(simId: string): Promise<ProfilesRealtime> {
  return apiData<ProfilesRealtime>(`/api/simulation/${simId}/profiles/realtime`);
}

export function getConfigRealtime(simId: string): Promise<ConfigRealtime> {
  return apiData<ConfigRealtime>(`/api/simulation/${simId}/config/realtime`);
}

/** Save user edits to the round + event config of a prepared simulation. */
export function updateConfig(
  simId: string,
  patch: { round_config?: Partial<RoundConfig>; event_config?: Partial<EventConfig> },
): Promise<SimulationConfig> {
  return apiData<SimulationConfig>(`/api/simulation/${simId}/config`, {
    method: "PUT",
    json: patch,
  });
}

export type RunStatus =
  | "starting"
  | "running"
  | "completed"
  | "stopped"
  | "failed";

/** Convergence snapshot of one round (backend engine.round_metrics); round 0 is the seed baseline. */
export interface RoundMetrics {
  round: number;
  requirements: number;
  new_requirements: number;
  spec_rate: number;
  confirm_rate: number;
  agenda_rate: number;
  d_spec: number;
  d_confirm: number;
  d_agenda: number;
}

/** Why a meeting ended: converged early, reached its bound, used up its extra rounds, or was stopped. */
export type EndReason = "converged" | "max_rounds" | "budget" | "stopped";

/** Progress of one meeting run (mirrors backend RunState + process_alive). */
export interface RunState {
  simulation_id: string;
  status: RunStatus;
  total_rounds: number;
  current_round: number;
  phase: string | null;
  speaker: string | null;
  utterance_count: number;
  requirements: number;
  specified: number;
  confirmed: number;
  end_reason: EndReason | null;
  /** One snapshot per round, for the convergence table in Step 3. */
  metrics_history?: RoundMetrics[];
  error: string | null;
  started_at: string | null;
  updated_at: string | null;
  completed_at: string | null;
  process_alive?: boolean;
  consensus_index?: number;
  /** Meeting episodes Zep had not processed when the run ended. */
  graph_pending_episodes?: number;
  /** Meeting batches Zep refused; their content never reached the graph. */
  graph_failed_batches?: number;
}

/** One meeting action read from the OASIS transcript. */
export interface Utterance {
  rowid: number;
  agent_id: number;
  speaker: string;
  role: string;
  action: string;
  content: string;
  post_id: number | null;
  comment_id: number | null;
  post_content: string;
  evidence: string;
  evidence_verified: boolean | null;
  /** Round the utterance was spoken in (0 is the opening seed). */
  round?: number;
  /** True for turns spoken in the BA's closing pass. */
  closing?: boolean;
  /** When the meeting logged the utterance (ISO 8601, UTC). */
  timestamp?: string;
}

export interface TranscriptPage {
  simulation_id: string;
  utterances: Utterance[];
  next_rowid: number;
}

/**
 * Start the meeting run. The chosen recommended_rounds — the estimate or the
 * user's edit — overrides the config's value; graph memory update defaults on.
 * force stops a previous run that is still marked running before starting.
 */
export function startSimulation(
  simId: string,
  recommendedRounds?: number,
  enableGraphMemory?: boolean,
  force?: boolean,
): Promise<RunState> {
  return apiData<RunState>("/api/simulation/start", {
    method: "POST",
    json: {
      simulation_id: simId,
      ...(recommendedRounds ? { recommended_rounds: recommendedRounds } : {}),
      ...(enableGraphMemory !== undefined
        ? { enable_graph_memory_update: enableGraphMemory }
        : {}),
      ...(force ? { force: true } : {}),
    },
  });
}

/** Ask a running meeting to stop after the current turn. */
export function stopSimulation(
  simId: string,
): Promise<{ simulation_id: string; stopping: boolean }> {
  return apiData("/api/simulation/stop", {
    method: "POST",
    json: { simulation_id: simId },
  });
}

/** Latest run progress for polling while a meeting runs. */
export function getRunStatus(simId: string): Promise<RunState> {
  return apiData<RunState>(`/api/simulation/${simId}/run-status`);
}

/** Meeting utterances after a rowid cursor, oldest first. */
export function getTranscript(
  simId: string,
  afterRowid = 0,
): Promise<TranscriptPage> {
  return apiData<TranscriptPage>(
    `/api/simulation/${simId}/run-status/detail?after_rowid=${afterRowid}`,
  );
}

/** State of the OASIS environment a finished meeting keeps open. */
export interface EnvStatus {
  simulation_id: string;
  env_alive: boolean;
  status: "alive" | "stopped";
  updated_at: string | null;
  message: string;
}
/** Whether that environment is still open for commands. */
export function getEnvStatus(simId: string): Promise<EnvStatus> {
  return apiData<EnvStatus>("/api/simulation/env-status", {
    method: "POST",
    json: { simulation_id: simId },
  });
}
/** Close the OASIS environment a finished meeting kept open; never stops a running meeting. */
export function closeSimulationEnv(
  simId: string,
  timeout?: number,
): Promise<{
  simulation_id: string;
  closed: boolean;
  message: string;
  timestamp?: string;
}> {
  return apiData("/api/simulation/close-env", {
    method: "POST",
    json: { simulation_id: simId, ...(timeout !== undefined && { timeout }) },
  });
}
export interface ActionItem {
  rowid: number;
  agent_id: number;
  speaker: string;
  role: string;
  action: string;
  info: Record<string, unknown>;
  created_at: string;
}
export interface ActionsPage {
  simulation_id: string;
  actions: ActionItem[];
  total: number;
  limit: number;
  offset: number;
}
export function getSimulationActions(
  simId: string,
  params?: { role?: string; action?: string; limit?: number; offset?: number },
): Promise<ActionsPage> {
  const query = new URLSearchParams();
  if (params?.role) query.set("role", params.role);
  if (params?.action) query.set("action", params.action);
  if (params?.limit) query.set("limit", String(params.limit));
  if (params?.offset) query.set("offset", String(params.offset));
  const qs = query.toString();
  return apiData<ActionsPage>(`/api/simulation/${simId}/actions${qs ? `?${qs}` : ""}`);
}
export interface PostItem {
  post_id: number;
  user_id: number;
  content: string;
  created_at: string;
  num_likes: number;
  num_dislikes: number;
  num_shares: number;
}
export function getSimulationPosts(
  simId: string,
  params?: { limit?: number; offset?: number },
): Promise<{ simulation_id: string; posts: PostItem[]; total: number }> {
  const query = new URLSearchParams();
  if (params?.limit) query.set("limit", String(params.limit));
  if (params?.offset) query.set("offset", String(params.offset));
  const qs = query.toString();
  return apiData(`/api/simulation/${simId}/posts${qs ? `?${qs}` : ""}`);
}
export interface CommentItem {
  comment_id: number;
  post_id: number;
  user_id: number;
  content: string;
  created_at: string;
}
export function getSimulationComments(
  simId: string,
  params?: { post_id?: number; limit?: number; offset?: number },
): Promise<{ simulation_id: string; comments: CommentItem[]; total: number }> {
  const query = new URLSearchParams();
  if (params?.post_id) query.set("post_id", String(params.post_id));
  if (params?.limit) query.set("limit", String(params.limit));
  if (params?.offset) query.set("offset", String(params.offset));
  const qs = query.toString();
  return apiData(`/api/simulation/${simId}/comments${qs ? `?${qs}` : ""}`);
}

/** One verbatim meeting statement, as `lookup_meeting_transcript` returns it. */
export interface TranscriptUtterance {
  rowid: number;
  agent_id: number;
  speaker: string;
  role: string;
  role_group?: string | null;
  action: string;
  content: string;
  post_id?: number | null;
  evidence?: string;
  evidence_verified?: boolean | null;
  agenda_topic?: string;
}

/** Statements on one requirement thread (the meeting's post id). */
export function lookupTranscript(simId: string, postId: number): Promise<TranscriptUtterance[]> {
  return apiData<{ utterances: TranscriptUtterance[] }>("/api/agent/tools/lookup_meeting_transcript", {
    method: "POST",
    json: { simulation_id: simId, post_id: postId, limit: 50 },
  }).then((data) => data.utterances);
}
