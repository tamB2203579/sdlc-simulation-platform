/**
 * Shared, phase-agnostic types + presentation helpers for the graph view.
 *
 * These are reused by every phase that renders a knowledge graph (ontology
 * topology, temporal memory, etc.). Pure module — no React, no phase data — so
 * it is safe to import from server components, client components, and libs.
 */

/** A node in the force-directed graph (d3-force mutates x/y/vx/vy/fx/fy). */
export interface GraphNode {
  id: string;
  label: string;
  type: string;
  summary?: string;
  attributes?: Record<string, unknown>;
  createdAt?: string | null;
  x?: number;
  y?: number;
  fx?: number | null;
  fy?: number | null;
}

/** A link between two nodes; d3-force rewrites source/target to node refs. */
export interface GraphLink {
  id: string;
  source: string | GraphNode;
  target: string | GraphNode;
  type: string;
  fact?: string;
  sourceName?: string;
  targetName?: string;
  attributes?: Record<string, unknown>;
  createdAt?: string | null;
}

/** Nodes + links payload consumed by {@link ForceGraph} / {@link GraphPanel}. */
export interface GraphData {
  nodes: GraphNode[];
  links: GraphLink[];
}

/** Maps an entity/node type to a fill color. */
export type GraphColorFn = (type: string) => string;

/** Categorical node palette anchored on the project's brand tokens (theme.css). */
export const NODE_PALETTE = [
  "var(--chart-1)", // Brand Primary (#1F5CA9)
  "var(--chart-2)", // Brand Secondary (#00AFEF)
  "var(--chart-3)", // Brand Tertiary (#059669)
  "#4f46e5",        // Indigo
  "#0d9488",        // Teal
  "#0284c7",        // Sky
  "#7c3aed",        // Violet
  "#d97706",        // Amber
  "#e11d48",        // Rose
  "var(--chart-4)", // Brand Slate (#64748B)
];

/**
 * Build a stable color function for a set of node types: each type is indexed
 * into the categorical palette in the order given, so colors stay consistent
 * across the graph, its legend, and re-renders.
 */
export function colorForType(types: string[]): GraphColorFn {
  const order = new Map(types.map((t, i) => [t, i]));
  return (type: string) =>
    NODE_PALETTE[(order.get(type) ?? 0) % NODE_PALETTE.length];
}
