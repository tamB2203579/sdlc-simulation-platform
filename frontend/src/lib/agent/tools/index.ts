/** Report agent tools, bound to the request context; only `generate_diagram` has a side effect. */

import type { AgentContext } from "../context";
import { generateDiagramTool } from "./diagrams";
import { insightForgeTool, panoramaSearchTool, quickSearchTool } from "./knowledge-graph";
import { overviewTool } from "./overview";
import { requirementsTool } from "./requirements";
import { readSrsTool, rewriteSrsTool } from "./srs";
import { transcriptTool } from "./transcript";

export function buildTools(context: AgentContext) {
  return {
    quick_search: quickSearchTool(context),
    insight_forge: insightForgeTool(context),
    panorama_search: panoramaSearchTool(context),
    lookup_meeting_transcript: transcriptTool(context),
    lookup_requirements: requirementsTool(context),
    get_simulation_overview: overviewTool(context),
    read_srs: readSrsTool(context),
    rewrite_srs: rewriteSrsTool(context),
    generate_diagram: generateDiagramTool(context),
  };
}

export type AgentTools = ReturnType<typeof buildTools>;
