/**
 * Shared domain types mirroring the backend API contracts.
 * These describe the Input Ingestion slice (project create + graph read).
 */

/** Lifecycle status of a project as reported by the backend (Step 1). */
export type ProjectStatus =
  | "created"
  | "ontology_generated"
  | "graph_building"
  | "graph_completed"
  | "failed";

/** An attribute definition on an ontology entity or edge type. */
export interface OntologyAttribute {
  name: string;
  type?: string;
  description?: string;
}

/** An ontology schema entity/edge type. */
export interface OntologyType {
  name: string;
  description?: string;
  attributes?: OntologyAttribute[];
  examples?: string[];
  source_targets?: { source: string; target: string }[];
}

/** The generated ontology schema. */
export interface Ontology {
  entity_types: OntologyType[];
  edge_types: OntologyType[];
}

/** A project record returned by the backend. */
export interface Project {
  project_id: string;
  name: string;
  status: ProjectStatus;
  created_at?: string;
  updated_at?: string;
  files?: { filename: string; size: number }[];
  total_text_length?: number;
  ontology?: Ontology | null;
  analysis_summary?: string | null;
  graph_id?: string | null;
  graph_build_task_id?: string | null;
  zep_batch_id?: string | null;
  graph_node_count?: number;
  graph_edge_count?: number;
  simulation_requirement?: string | null;
  error?: string | null;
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
