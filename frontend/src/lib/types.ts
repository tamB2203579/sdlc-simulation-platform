/**
 * Shared domain types mirroring the backend API contracts.
 * These describe the Input Ingestion slice (project create + graph read).
 */

/** Lifecycle status of a project as reported by the backend. */
export type ProjectStatus =
  | "created"
  | "ingesting"
  | "ready"
  | "simulating"
  | "failed";

/** A project record returned by the backend. */
export interface Project {
  project_id: string;
  name: string;
  description: string;
  status: ProjectStatus;
  created_at: string;
  file_names: string[];
}

/** A node in the temporal knowledge graph. */
export interface GraphNode {
  id: string;
  label: string;
  type: string;
  attributes?: Record<string, unknown>;
}

/** An edge in the temporal knowledge graph. */
export interface GraphEdge {
  id: string;
  source: string;
  target: string;
  type: string;
  attributes?: Record<string, unknown>;
}

/** Nodes + edges payload for the graph view. */
export interface GraphData {
  nodes: GraphNode[];
  edges: GraphEdge[];
}

/** Payload for creating a project from a brief + uploaded documents. */
export interface CreateProjectInput {
  description: string;
  files: File[];
}
