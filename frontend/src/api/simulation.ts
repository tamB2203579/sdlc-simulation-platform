/**
 * Simulation session endpoints (Step 2: setup & review).
 *
 *   POST /api/simulation/create                      → create a session
 *   GET  /api/simulation/:id                         → session state
 *   POST /api/simulation/prepare                     → async personalize + config
 *   POST /api/simulation/prepare/status              → poll prepare progress
 *   GET  /api/simulation/:id/profiles[/realtime]     → generated personas
 *   GET  /api/simulation/:id/config[/realtime]       → generated config
 *   PUT  /api/simulation/:id/config                  → save config edits
 *   POST /api/simulation/start                        → start the meeting run
 *   POST /api/simulation/:id/stop                     → stop after the current turn
 *   GET  /api/simulation/:id/run-status               → run progress (polling)
 *   GET  /api/simulation/:id/transcript               → meeting utterances
 *   GET  /api/simulation/:id/events                   → meeting timeline events
 * All wrap the backend's { success, data } envelope.
 */

import { apiData } from "@/api/client";

export type SimulationStatus =
  | "created"
  | "preparing"
  | "ready"
  | "running"
  | "paused"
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
  max_rounds: number;
  complexity?: string;
  reasoning?: string;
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
  end_reason: string | null;
  error: string | null;
  started_at: string | null;
  updated_at: string | null;
  completed_at: string | null;
  process_alive?: boolean;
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
}

export interface TranscriptPage {
  simulation_id: string;
  utterances: Utterance[];
  next_rowid: number;
}

export interface RunEvent {
  event: string;
  timestamp: string;
  [key: string]: unknown;
}

export interface EventsPage {
  simulation_id: string;
  events: RunEvent[];
  next_after: number;
}

/**
 * Start the meeting run (S2-09). The chosen max_rounds — the estimate or the
 * user's edit — overrides the config's value; graph memory update defaults on.
 */
export function startSimulation(
  simId: string,
  maxRounds?: number,
  enableGraphMemory?: boolean,
): Promise<RunState> {
  return apiData<RunState>("/api/simulation/start", {
    method: "POST",
    json: {
      simulation_id: simId,
      ...(maxRounds ? { max_rounds: maxRounds } : {}),
      ...(enableGraphMemory !== undefined
        ? { enable_graph_memory_update: enableGraphMemory }
        : {}),
    },
  });
}

/** Ask a running meeting to stop after the current turn. */
export function stopSimulation(
  simId: string,
): Promise<{ simulation_id: string; stopping: boolean }> {
  return apiData(`/api/simulation/${simId}/stop`, { method: "POST" });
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
    `/api/simulation/${simId}/transcript?after_rowid=${afterRowid}`,
  );
}

/** Meeting timeline events after a line cursor, oldest first. */
export function getRunEvents(simId: string, after = 0): Promise<EventsPage> {
  return apiData<EventsPage>(`/api/simulation/${simId}/events?after=${after}`);
}
