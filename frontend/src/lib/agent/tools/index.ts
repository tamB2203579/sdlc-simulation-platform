/**
 * The report agent's tool set.
 *
 * All four tools are read-only: the agent can look things up, never change
 * anything. They are bound to one request's context so the model cannot choose
 * a different simulation or graph.
 */

import type { AgentContext } from "../context";
import { knowledgeGraphTool } from "./knowledge-graph";
import { overviewTool } from "./overview";
import { requirementsTool } from "./requirements";
import { transcriptTool } from "./transcript";

export function buildTools(context: AgentContext) {
  return {
    query_knowledge_graph: knowledgeGraphTool(context),
    lookup_meeting_transcript: transcriptTool(context),
    lookup_requirements: requirementsTool(context),
    get_simulation_overview: overviewTool(context),
  };
}

export type AgentTools = ReturnType<typeof buildTools>;
