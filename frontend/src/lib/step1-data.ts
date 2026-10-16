/**
 * Phase 1 (Prior Knowledge Base Build) view-model helpers.
 *
 * Turns a backend {@link Project} into the data the Phase 1 workspace renders:
 * the entity/relation type legend, the phase step statuses, build counts, and a
 * mapper from the backend graph to the D3 force view. `buildSampleGraph` remains
 * only as an offline/empty fallback — the real graph comes from `/api/graph/data`.
 */

import type { ApiGraphData } from "@/api/graph";
import type { GraphData, GraphLink, GraphNode } from "@/components/graph/types";
import type { Project } from "@/lib/types";

/** Map the backend graph payload to the force-view's {nodes, links} shape. */
export function mapGraphData(api: ApiGraphData): GraphData {
  const nodeNameById = new Map<string, string>();
  const nodes: GraphNode[] = api.nodes.map((n, idx) => {
    const id = n.id || n.uuid || `n${idx}`;
    const label = n.label || n.name || `Entity ${idx + 1}`;
    const primaryLabel = n.labels?.find((l) => l !== "Entity" && l !== "Node");
    nodeNameById.set(id, label);
    return {
      id,
      label,
      type: n.type || primaryLabel || n.labels?.[0] || "Entity",
      summary: n.summary,
      attributes: n.attributes,
      createdAt: n.created_at,
    };
  });

  const links: GraphLink[] = api.edges.map((e, idx) => {
    const source = e.source || e.source_node_uuid || "";
    const target = e.target || e.target_node_uuid || "";
    return {
      id: e.id || e.uuid || `e${idx}`,
      source,
      target,
      type: e.type || e.name || e.fact_type || "RELATED_TO",
      fact: e.fact,
      sourceName: e.source_node_name || nodeNameById.get(source) || source,
      targetName: e.target_node_name || nodeNameById.get(target) || target,
      attributes: e.attributes,
      createdAt: e.created_at || e.valid_at,
    };
  });

  return { nodes, links };
}

/** Status of a single phase step, driving its badge + styling. */
export type StepStatus = "completed" | "in_progress" | "ready" | "pending";

export interface PhaseStep {
  index: string;
  title: string;
  description: string;
  status: StepStatus;
}

/** Resolve the real entity type names to display from generated ontology. */
export function entityTypeNames(project: Project | null): string[] {
  return project?.ontology?.entity_types?.map((t) => t.name) ?? [];
}

/** Resolve the real relation type names to display from generated ontology. */
export function relationTypeNames(project: Project | null): string[] {
  return project?.ontology?.edge_types?.map((t) => t.name) ?? [];
}

/** Small deterministic PRNG so the sample graph layout is stable per project. */
function mulberry32(seed: number): () => number {
  let a = seed;
  return () => {
    a |= 0;
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** Hash a string to a seed, so the same project always lays out the same way. */
export function seedFrom(text: string): number {
  let h = 2166136261;
  for (let i = 0; i < text.length; i++) {
    h ^= text.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
}

/**
 * Build a representative entity-relation graph from the ontology type names.
 * Distributes `nodeCount` nodes across the entity types and wires `edgeCount`
 * relations between them using the relation types. Deterministic per seed.
 */
export function buildSampleGraph(
  entityTypes: string[],
  relationTypes: string[],
  nodeCount: number,
  edgeCount: number,
  seed = 1,
): GraphData {
  const rand = mulberry32(seed);
  const nodes: GraphNode[] = Array.from({ length: nodeCount }, (_, i) => {
    const type = entityTypes[i % entityTypes.length];
    return { id: `n${i}`, label: `${type} ${Math.floor(i / entityTypes.length) + 1}`, type };
  });

  const links: GraphLink[] = [];
  const seen = new Set<string>();
  let guard = 0;
  while (links.length < edgeCount && guard < edgeCount * 12) {
    guard++;
    const a = Math.floor(rand() * nodes.length);
    const b = Math.floor(rand() * nodes.length);
    if (a === b) continue;
    const key = a < b ? `${a}-${b}` : `${b}-${a}`;
    if (seen.has(key)) continue;
    seen.add(key);
    links.push({
      id: `e${links.length}`,
      source: nodes[a].id,
      target: nodes[b].id,
      type: relationTypes[links.length % relationTypes.length],
    });
  }

  return { nodes, links };
}

/** GraphRAG build counts: real graph counts (0 before build) + schema types. */
export function graphStats(project: Project | null): {
  nodes: number;
  edges: number;
  schemaTypes: number;
} {
  const entityCount = project?.ontology?.entity_types?.length ?? 0;
  const edgeTypeCount = project?.ontology?.edge_types?.length ?? 0;
  return {
    nodes: project?.graph_node_count ?? 0,
    edges: project?.graph_edge_count ?? 0,
    schemaTypes: entityCount + edgeTypeCount,
  };
}

/** Phase label shown in the right-panel header. */
export const PHASE_LABEL = "PHASE 01 OF 05";
export const PHASE_TITLE = "Prior Knowledge Base Build";

/** Derive the three Phase 1 step statuses from the project's lifecycle status. */
export function phaseSteps(project: Project | null): PhaseStep[] {
  const status = project?.status;
  const hasOntology = Boolean(project?.ontology?.entity_types?.length);
  const ontologyDone =
    hasOntology ||
    status === "ontology_generated" ||
    status === "graph_building" ||
    status === "graph_completed";
  const graphBuilding = status === "graph_building";
  const graphDone = status === "graph_completed";
  return [
    {
      index: "01",
      title: "Ontology Generation",
      description: "LLM extracts seeds and structures the domain ontology.",
      status: ontologyDone ? "completed" : "in_progress",
    },
    {
      index: "02",
      title: "GraphRAG Build",
      description:
        "Documents are chunked to extract the entity-relation knowledge graph.",
      status: graphDone
        ? "completed"
        : graphBuilding
          ? "in_progress"
          : ontologyDone
            ? "ready"
            : "pending",
    },
    {
      index: "03",
      title: "Graph Verification & Confirmation",
      description:
        "Graph indexed and ready for simulation environment initialization.",
      status: graphDone ? "ready" : "pending",
    },
  ];
}
