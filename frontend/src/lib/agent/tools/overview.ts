/**
 * Tool: one-shot project overview.
 *
 * Reads the simulation, its config, run status, participant profiles and the
 * project record in parallel and folds them into a short brief. The agent is
 * told to call this once at the start of a conversation, so it should stay
 * cheap: a few hundred characters, not the raw documents.
 *
 * `loadOverview` is also the grounding source for the starter questions in an
 * empty chat, so it returns the full payload and the tool applies the budget.
 */

import { tool } from "ai";
import { z } from "zod";

import { callBackend } from "../backend";
import { fitToBudget, truncateText } from "../budget";
import { AGENT_LIMITS } from "../config";
import type { AgentContext } from "../context";

interface SimulationState {
  simulation_id: string;
  project_id: string;
  graph_id: string | null;
  status: string;
  created_at?: string;
  updated_at?: string;
}

interface SimulationConfig {
  simulation_requirement?: string;
  round_config?: { recommended_rounds?: number };
  event_config?: {
    hot_topics?: string[];
    narrative_direction?: string;
    initial_posts?: { post_id?: string; content?: string; poster_type?: string }[];
  };
  generation_reasoning?: string;
}

interface RunState {
  status: string;
  total_rounds: number;
  current_round: number;
  utterance_count: number;
  requirements: number;
  specified: number;
  consensus_index?: number;
  end_reason: string | null;
}

interface Profile {
  agent_id: number;
  name: string;
  role: string;
}

interface Project {
  project_id: string;
  name?: string;
  status?: string;
  simulation_requirement?: string | null;
  analysis_summary?: string | null;
  graph_id?: string | null;
}

const BRIEF_CHARS = 500;
const DIRECTION_CHARS = 300;
const SEED_POST_CHARS = 240;
const MAX_SEED_POSTS = 5;

/** Everything the tools and the starter questions need about this run. */
export async function loadOverview(context: AgentContext) {
  const [simulation, config, run, profiles, project] = await Promise.allSettled([
    callBackend<SimulationState>(`/api/simulation/${context.simulationId}`),
    callBackend<SimulationConfig>(`/api/simulation/${context.simulationId}/config`),
    callBackend<RunState>(`/api/simulation/${context.simulationId}/run-status`),
    callBackend<Profile[]>(`/api/simulation/${context.simulationId}/profiles`),
    context.projectId
      ? callBackend<Project>(`/api/graph/project/${context.projectId}`)
      : Promise.reject(new Error("No project id in the request context")),
  ]);

  const unavailable: string[] = [];
  const take = <T>(result: PromiseSettledResult<T>, name: string): T | null => {
    if (result.status === "fulfilled") return result.value;
    unavailable.push(name);
    return null;
  };

  const sim = take(simulation, "simulation");
  const cfg = take(config, "config");
  const runState = take(run, "run");
  const people = take(profiles, "profiles");
  const proj = take(project, "project");

  return {
    project: {
      name: proj?.name ?? "",
      brief: truncateText(
        proj?.simulation_requirement ?? cfg?.simulation_requirement ?? "",
        BRIEF_CHARS,
      ),
      analysis_summary: truncateText(proj?.analysis_summary ?? "", BRIEF_CHARS),
    },
    simulation: {
      status: sim?.status ?? "",
      graph_id: sim?.graph_id ?? context.graphId ?? "",
      created_at: sim?.created_at ?? "",
    },
    config: {
      recommended_rounds: cfg?.round_config?.recommended_rounds ?? 0,
      hot_topics: cfg?.event_config?.hot_topics ?? [],
      narrative_direction: truncateText(
        cfg?.event_config?.narrative_direction ?? "",
        DIRECTION_CHARS,
      ),
      seed_posts: (cfg?.event_config?.initial_posts ?? [])
        .slice(0, MAX_SEED_POSTS)
        .map((post) => ({
          poster: post.poster_type ?? "",
          content: truncateText(post.content ?? "", SEED_POST_CHARS),
        })),
    },
    run: {
      status: runState?.status ?? "",
      total_rounds: runState?.total_rounds ?? 0,
      current_round: runState?.current_round ?? 0,
      utterance_count: runState?.utterance_count ?? 0,
      requirements: runState?.requirements ?? 0,
      specified: runState?.specified ?? 0,
      consensus_index: runState?.consensus_index ?? 0,
      end_reason: runState?.end_reason ?? null,
    },
    participants: (people ?? []).map((profile) => ({
      agent_id: profile.agent_id,
      name: profile.name,
      role: profile.role,
    })),
    ...(unavailable.length ? { unavailable } : {}),
  };
}

export type OverviewPayload = Awaited<ReturnType<typeof loadOverview>>;

export function overviewTool(context: AgentContext) {
  return tool({
    description:
      "Load the project and run overview in one call: project brief, simulation config (hot topics, narrative " +
      "direction, seed posts), run progress (rounds, consensus index, requirement counts) and the participant list. " +
      "Call it once at the start of a conversation, not on every turn.",
    inputSchema: z.object({}),
    execute: async () =>
      fitToBudget(await loadOverview(context), AGENT_LIMITS.toolOutputChars.overview),
  });
}
