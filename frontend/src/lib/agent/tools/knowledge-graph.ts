/**
 * Tools: search the project knowledge graph three ways.
 *
 * - `quick_search`: one hybrid search for a specific fact.
 * - `insight_forge`: LLM sub-queries, then the entities behind the matched
 *   edges with their facts and the relation chains between them.
 * - `panorama_search`: the whole graph ranked by the query, current facts
 *   separated from expired ones.
 *
 * The backend returns full Zep entities (attributes, episodes, uuids); the
 * model only needs names, summaries and one-line facts, so each payload is
 * compacted here and cut at a character budget before it reaches the prompt.
 */

import { tool } from "ai";
import { z } from "zod";

import { callBackend } from "../backend";
import { trimFieldsToBudget, truncateText } from "../budget";
import { AGENT_LIMITS } from "../config";
import type { AgentContext } from "../context";
import { boundedInt, describeError, optionalText } from "./shared";

interface RawEntity {
  uuid?: string;
  name?: string;
  summary?: string;
  labels?: string[];
}

interface RawInsightEntity extends RawEntity {
  type?: string;
  related_facts?: string[];
}

interface RawEdge {
  name?: string;
  fact?: string;
  fact_type?: string;
  active?: boolean;
  source_node_uuid?: string;
  target_node_uuid?: string;
}

interface Constraints {
  entities: RawEntity[];
  edges: RawEdge[];
}

interface QuickSearchResponse {
  graph_id: string;
  query: string;
  entities: RawEntity[];
  edges: RawEdge[];
  neighbors: { seed_nodes: number; edges_added: number; truncated: boolean } | null;
  constraints: Constraints;
}

interface InsightForgeResponse {
  graph_id: string;
  query: string;
  sub_queries: string[];
  degraded: boolean;
  truncated: boolean;
  facts: string[];
  entities: RawInsightEntity[];
  relationship_chains: string[];
  constraints: Constraints;
}

interface PanoramaFact {
  fact: string;
  name: string;
  from: string;
  to: string;
  valid_at: string | null;
  invalid_at: string | null;
  expired_at: string | null;
}

interface PanoramaResponse {
  graph_id: string;
  query: string;
  active_facts: PanoramaFact[];
  historical_facts: PanoramaFact[];
  entities: RawEntity[];
  entity_types: Record<string, number>;
  counts: {
    nodes: number;
    edges: number;
    active_facts: number;
    historical_facts: number;
  };
  truncated: boolean;
}

const SUMMARY_CHARS = 300;
const FACT_CHARS = 240;
const ENTITY_FACTS = 3;

// Insight forge and panorama make several Zep calls (or read the whole graph) and can exceed 15 s.
const GRAPH_TIMEOUT_MS = 60_000;

/** A model-supplied boolean; blank or missing means the default. */
function booleanFlag(fallback: boolean) {
  return z.preprocess(
    (value) =>
      typeof value === "string" ? value.trim().toLowerCase() === "true" : value,
    z.boolean().default(fallback),
  );
}

const querySchema = z
  .string()
  .min(2)
  .max(300)
  .describe("Natural-language search query for the graph.");

function graphTarget(context: AgentContext) {
  return {
    ...(context.graphId ? { graph_id: context.graphId } : {}),
    ...(context.projectId ? { project_id: context.projectId } : {}),
    simulation_id: context.simulationId,
  };
}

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
  return {
    name: edge.name || edge.fact_type || "",
    fact: truncateText(edge.fact ?? "", FACT_CHARS),
    active: edge.active !== false,
    ...(from && to ? { from, to } : {}),
  };
}

function compactConstraints(constraints: Constraints) {
  return {
    entities: constraints.entities.map((entity) => entity.name ?? ""),
    edges: constraints.edges.map((edge) => truncateText(edge.fact || edge.name || "", FACT_CHARS)),
  };
}

function compactPanoramaFact(item: PanoramaFact, historical: boolean) {
  return {
    fact: truncateText(item.fact, FACT_CHARS),
    ...(item.from && item.to ? { from: item.from, to: item.to } : {}),
    ...(historical
      ? { valid_at: item.valid_at, until: item.invalid_at ?? item.expired_at }
      : {}),
  };
}

export function quickSearchTool(context: AgentContext) {
  return tool({
    description:
      "Quick knowledge-graph lookup for one specific fact, term or entity: a single search that " +
      "returns the best-matching relations and entities. Use it to check a detail or a definition; " +
      "use insight_forge for questions that span several topics and panorama_search for the big picture.",
    inputSchema: z.object({
      query: querySchema,
      limit: boundedInt(1, 50, 10).describe("How many relations to return (default 10)."),
      include_neighbors: booleanFlag(false).describe(
        "Also return relations one hop around the matched entities; use when asking how something " +
          "connects to other rules or entities.",
      ),
    }),
    execute: async ({ query, limit, include_neighbors }) => {
      try {
        const data = await callBackend<QuickSearchResponse>("/api/agent/tools/quick_search", {
          method: "POST",
          json: { ...graphTarget(context), query, limit, include_neighbors },
          timeoutMs: GRAPH_TIMEOUT_MS,
        });

        const nameById = new Map(
          data.entities
            .filter((entity) => entity.uuid && entity.name)
            .map((entity) => [entity.uuid as string, entity.name as string]),
        );

        // Entities survive first: they are shorter than edge facts and carry the [G:] anchors.
        return trimFieldsToBudget(
          {
            query: data.query,
            entities: data.entities.map(compactEntity),
            edges: data.edges.map((edge) => compactEdge(edge, nameById)),
            constraints: compactConstraints(data.constraints),
          },
          ["edges", "entities"],
          AGENT_LIMITS.toolOutputChars.graph,
        );
      } catch (error) {
        return { error: describeError(error, "The knowledge graph could not be searched") };
      }
    },
  });
}

export function insightForgeTool(context: AgentContext) {
  return tool({
    description:
      "Deep knowledge-graph analysis for a question that spans several topics: it splits the question " +
      "into sub-queries, searches each, and returns the key facts, the entities involved with their own " +
      "facts, and the relation chains between them (A --[RELATION]--> B). Slower than quick_search; use it " +
      "for how actors, rules and processes connect.",
    inputSchema: z.object({
      query: querySchema,
      report_context: optionalText(z.string().max(1000)).describe(
        "What the answer is for (the section or question being worked on); sharpens the sub-queries.",
      ),
    }),
    execute: async ({ query, report_context }) => {
      try {
        const data = await callBackend<InsightForgeResponse>("/api/agent/tools/insight_forge", {
          method: "POST",
          json: {
            ...graphTarget(context),
            query,
            ...(report_context ? { report_context } : {}),
          },
          timeoutMs: GRAPH_TIMEOUT_MS,
        });

        const trimmed = trimFieldsToBudget(
          {
            query: data.query,
            sub_queries: data.sub_queries,
            degraded: data.degraded,
            facts: data.facts.map((fact) => truncateText(fact, FACT_CHARS)),
            entities: data.entities.map((entity) => ({
              ...compactEntity(entity),
              type: entity.type ?? "",
              related_facts: (entity.related_facts ?? [])
                .slice(0, ENTITY_FACTS)
                .map((fact) => truncateText(fact, FACT_CHARS)),
            })),
            relationship_chains: data.relationship_chains,
            constraints: compactConstraints(data.constraints),
          },
          // Chains repeat what entities and facts already say; entities carry the [G:] anchors.
          ["relationship_chains", "facts", "entities"],
          AGENT_LIMITS.toolOutputChars.insight,
        );
        return data.truncated ? { ...trimmed, truncated: true } : trimmed;
      } catch (error) {
        return { error: describeError(error, "The knowledge graph could not be analysed") };
      }
    },
  });
}

export function panoramaSearchTool(context: AgentContext) {
  return tool({
    description:
      "Panoramic view of the whole knowledge graph: every current fact and every expired or superseded " +
      "fact (with its validity period), plus the matching entities and a count per entity type, ranked by " +
      "the query. Use it for an overview of the domain or to see how something changed over time.",
    inputSchema: z.object({
      query: querySchema.describe("Ranks the facts and entities; it does not filter them."),
      include_expired: booleanFlag(true).describe(
        "Also return expired or superseded facts (default true).",
      ),
      limit: boundedInt(1, 100, 50).describe("Facts per list (default 50)."),
    }),
    execute: async ({ query, include_expired, limit }) => {
      try {
        const data = await callBackend<PanoramaResponse>("/api/agent/tools/panorama_search", {
          method: "POST",
          json: { ...graphTarget(context), query, include_expired, limit },
          timeoutMs: GRAPH_TIMEOUT_MS,
        });

        const trimmed = trimFieldsToBudget(
          {
            query: data.query,
            counts: data.counts,
            entity_types: data.entity_types,
            active_facts: data.active_facts.map((item) => compactPanoramaFact(item, false)),
            historical_facts: data.historical_facts.map((item) => compactPanoramaFact(item, true)),
            entities: data.entities.map(compactEntity),
          },
          ["historical_facts", "entities", "active_facts"],
          AGENT_LIMITS.toolOutputChars.panorama,
        );
        return data.truncated ? { ...trimmed, truncated: true } : trimmed;
      } catch (error) {
        return { error: describeError(error, "The knowledge graph overview could not be loaded") };
      }
    },
  });
}
