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

export interface StartResponse {
  task_id?: string;
  status?: string;
  message?: string;
}

/**
 * Start the simulation run, optionally overriding the round count (S2-09).
 * The chosen max_rounds — the estimate or the user's edit — is passed here.
 * Not implemented on the backend yet; callers handle a 404 gracefully.
 */
export function startSimulation(
  simId: string,
  maxRounds?: number,
): Promise<StartResponse> {
  return apiData<StartResponse>(`/api/simulation/${simId}/start`, {
    method: "POST",
    json: maxRounds ? { max_rounds: maxRounds } : {},
  });
}
