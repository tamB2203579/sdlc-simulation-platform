/**
 * Shared knowledge-graph view-model helpers (used by every phase workspace).
 *
 * Maps the backend graph payload (`/api/graph/data`) to the D3 force view and
 * resolves the ontology type names that drive the graph legend and colours.
 */

import type { ApiGraphData } from "@/api/graph";
import type { GraphData, GraphLink, GraphNode } from "@/components/graph/types";
import type { Project } from "@/lib/types";

/** Map the backend graph payload to the force-view's {nodes, links} shape. */
export function mapGraphData(api: ApiGraphData): GraphData {
  const nodeIds = new Set<string>();
  const nodeNameById = new Map<string, string>();
  const nodes: GraphNode[] = [];
  (api.nodes ?? []).forEach((n, idx) => {
    const id = n.id || n.uuid || `n${idx}`;
    // A repeated id would stack two nodes on the same point in the force layout.
    if (nodeIds.has(id)) return;
    const label = n.label || n.name || `Entity ${idx + 1}`;
    const primaryLabel = n.labels?.find((l) => l !== "Entity" && l !== "Node");
    nodeIds.add(id);
    nodeNameById.set(id, label);
    nodes.push({
      id,
      label,
      type: n.type || primaryLabel || n.labels?.[0] || "Entity",
      summary: n.summary,
      attributes: n.attributes,
      createdAt: n.created_at,
    });
  });

  const links: GraphLink[] = [];
  (api.edges ?? []).forEach((e, idx) => {
    const source = e.source || e.source_node_uuid || "";
    const target = e.target || e.target_node_uuid || "";
    if (!nodeIds.has(source) || !nodeIds.has(target)) return;
    links.push({
      id: e.id || e.uuid || `e${idx}`,
      source,
      target,
      type: e.type || e.name || e.fact_type || "RELATED_TO",
      fact: e.fact,
      sourceName: e.source_node_name || nodeNameById.get(source) || source,
      targetName: e.target_node_name || nodeNameById.get(target) || target,
      attributes: e.attributes,
      createdAt: e.created_at || e.valid_at,
    });
  });

  return { nodes, links };
}

/** Resolve the real entity type names to display from generated ontology. */
export function entityTypeNames(project: Project | null): string[] {
  return project?.ontology?.entity_types?.map((t) => t.name) ?? [];
}

/** Resolve the real relation type names to display from generated ontology. */
export function relationTypeNames(project: Project | null): string[] {
  return project?.ontology?.edge_types?.map((t) => t.name) ?? [];
}
