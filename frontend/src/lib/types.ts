/** Domain types mirroring the backend API (project create + graph read). */

/** Lifecycle status of a project as reported by the backend. */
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

export interface OntologyType {
  name: string;
  description?: string;
  attributes?: OntologyAttribute[];
  examples?: string[];
  source_targets?: { source: string; target: string }[];
}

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
  /** Only on the create response: uploads that could not be read. */
  skipped_files?: { filename: string; reason: string }[];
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
  /** On the list and single-project responses: where the workflow stopped. */
  resume?: ProjectResume;
}

/** Workflow step (1-5) and page where a project's work stopped. */
export interface ProjectResume {
  step: number;
  path: string;
  simulation_id: string | null;
  report_id: string | null;
  done: boolean;
  failed: boolean;
  /** The latest simulation's meeting has ended, so a new simulation can continue it. */
  continuable: boolean;
}

/** Payload for creating a project from a brief + uploaded documents. */
export interface CreateProjectInput {
  description: string;
  files: File[];
}
