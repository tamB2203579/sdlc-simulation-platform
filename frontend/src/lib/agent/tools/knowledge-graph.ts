/**
 * Tool: search the project knowledge graph.
 *
 * Thin wrapper over `POST /api/agent/tools/query_knowledge_graph`. The backend
 * returns full Zep entities (attributes, episodes, uuids); the model only needs
 * names, summaries and one-line facts, so the payload is compacted here and cut
 * at a character budget before it reaches the prompt.
 */

import { tool } from "ai";
import { z } from "zod";

import { callBackend } from "../backend";
import { trimFieldsToBudget, truncateText } from "../budget";
import { AGENT_LIMITS } from "../config";
import type { AgentContext } from "../context";
import { boundedInt, describeError } from "./shared";

interface RawEntity {
  uuid?: string;
  name?: string;
  summary?: string;
  labels?: string[];
}

interface RawEdge {
  name?: string;
  fact?: string;
  fact_type?: string;
  active?: boolean;
  source_node_uuid?: string;
  target_node_uuid?: string;
  seed_uuid?: string;
  hop?: number;
}

interface GraphInsight {
  sub_queries: string[];
  degraded: boolean;
  truncated: boolean;
}

interface GraphToolResponse {
  graph_id: string;
  query: string;
  mode: "hybrid" | "insight";
  insight: GraphInsight;
  entities: RawEntity[];
  edges: RawEdge[];
  neighbors: {
    requested: boolean;
    seed_nodes: number;
    edges_added: number;
    truncated: boolean;
  };
  constraints: {
    entities: RawEntity[];
    edges: RawEdge[];
  };
  counts: {
    entities: number;
    edges: number;
    constraint_entities: number;
    constraint_edges: number;
  };
}

const SUMMARY_CHARS = 300;
const FACT_CHARS = 240;

/** A model-supplied boolean; blank or missing means false. */
const booleanFlag = z.preprocess(
  (value) =>
    typeof value === "string" ? value.trim().toLowerCase() === "true" : value,
  z.boolean().default(false),
);

/** A model-supplied enum; anything unrecognized falls back to the default. */
const searchMode = z.preprocess(
  (value) => (value === "hybrid" || value === "insight" ? value : undefined),
  z.enum(["hybrid", "insight"]).default("hybrid"),
);

const rerankerChoice = z.preprocess(
  (value) => (value === "rrf" || value === "cross_encoder" ? value : undefined),
  z.enum(["rrf", "cross_encoder"]).default("rrf"),
);

function compactEntity(entity: RawEntity) {
  return {
    name: entity.name ?? "",
    summary: truncateText(entity.summary ?? "", SUMMARY_CHARS),
    labels: (entity.labels ?? []).filter((label) => label !== "Entity" && label !== "Node"),
  };
}

function compactEdge(edge: RawEdge, nameById: Map<string, string>) {
  const from = edge.source_node_uuid ? nameById.get(edge.source_node_uuid) : undefined;
  const to = edge.target_node_uuid ? nameById.get(edge.target_node_uuid) : undefined;
  const via = edge.seed_uuid ? nameById.get(edge.seed_uuid) : undefined;
  return {
    name: edge.name || edge.fact_type || "",
    fact: truncateText(edge.fact ?? "", FACT_CHARS),
    active: edge.active !== false,
    ...(from && to ? { from, to } : {}),
    ...(via ? { via } : {}),
  };
}

export function knowledgeGraphTool(context: AgentContext) {
  return tool({
    description:
      "Search the project knowledge graph for domain entities, relations, business rules and constraints. " +
      "Use it for domain structure, terminology, policies and anything the stakeholders described about the business, " +
      "not for what a specific person said (use lookup_meeting_transcript for that). " +
      "Set include_neighbors when the question is how an entity connects to other entities or rules, " +
      "not for a plain definition lookup. Use mode insight when a question spans several topics; " +
      "use reranker cross_encoder when exact matches matter more than speed.",
    inputSchema: z.object({
      query: z.string().min(2).max(300).describe("Natural-language search query for the graph."),
      edge_limit: boundedInt(0, 50, 15),
      node_limit: boundedInt(1, 50, 10),
      mode: searchMode.describe(
        "hybrid runs one query; insight splits a complex question into sub-queries and merges them.",
      ),
      reranker: rerankerChoice.describe(
        "rrf is fast and the default; cross_encoder is slower but ranks exact matches better.",
      ),
      include_neighbors: booleanFlag.describe(
        "Also return the edges one hop around the top entities and the seed edge endpoints.",
      ),
    }),
    execute: async ({ query, edge_limit, node_limit, mode, reranker, include_neighbors }) => {
      try {
        const data = await callBackend<GraphToolResponse>(
          "/api/agent/tools/query_knowledge_graph",
          {
            method: "POST",
            json: {
              ...(context.graphId ? { graph_id: context.graphId } : {}),
              simulation_id: context.simulationId,
              query,
              edge_limit,
              node_limit,
              mode,
              reranker,
              include_neighbors,
            },
          },
        );

        const nameById = new Map(
          data.entities
            .filter((entity) => entity.uuid && entity.name)
            .map((entity) => [entity.uuid as string, entity.name as string]),
        );

        const payload = {
          graph_id: data.graph_id,
          query: data.query,
          mode: data.mode,
          insight: data.insight,
          entities: data.entities.map(compactEntity),
          edges: data.edges.map((edge) => compactEdge(edge, nameById)),
          constraints: {
            entities: data.constraints.entities.map((entity) => entity.name ?? ""),
            edges: data.constraints.edges.map(
              (edge) => truncateText(edge.fact || edge.name || "", FACT_CHARS),
            ),
          },
          neighbors: data.neighbors,
          counts: data.counts,
        };

        // Entities survive first: they are shorter than edge facts and carry the [G:] anchors.
        const trimmed = trimFieldsToBudget(
          payload,
          ["edges", "entities"],
          AGENT_LIMITS.toolOutputChars.graph,
        );

        // Trimming drops the tail of both lists; report what the model actually sees.
        return {
          ...trimmed,
          counts: {
            ...payload.counts,
            entities: trimmed.entities.length,
            edges: trimmed.edges.length,
          },
        };
      } catch (error) {
        return {
          error: describeError(error, "The knowledge graph could not be searched"),
        };
      }
    },
  });
}
