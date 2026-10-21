/**
 * Graph build + data endpoints (Step 02: GraphRAG build).
 *
 *   POST /api/graph/build                    → start a background build
 *   GET  /api/graph/build/status/:taskId     → poll build progress
 *   GET  /api/graph/data/:projectId          → the extracted {nodes, edges}
 * All wrap the backend's { success, data } envelope.
 */

import { apiData } from "@/api/client";

export interface ApiGraphNode {
  id?: string;
  uuid?: string;
  label?: string;
  name?: string;
  type?: string;
  labels?: string[];
  summary?: string;
  attributes?: Record<string, unknown>;
  created_at?: string | null;
}

export interface ApiGraphEdge {
  id?: string;
  uuid?: string;
  name?: string;
  source?: string;
  target?: string;
  source_node_uuid?: string;
  target_node_uuid?: string;
  source_node_name?: string;
  target_node_name?: string;
  type?: string;
  fact?: string;
  fact_type?: string;
  attributes?: Record<string, unknown>;
  created_at?: string | null;
  valid_at?: string | null;
  invalid_at?: string | null;
  expired_at?: string | null;
  episodes?: string[];
}

export interface ApiGraphData {
  graph_id?: string | null;
  nodes: ApiGraphNode[];
  edges: ApiGraphEdge[];
  node_count: number;
  edge_count: number;
}

export type BuildStatus = "pending" | "processing" | "completed" | "failed";

export interface BuildTask {
  task_id: string;
  status: BuildStatus;
  progress: number;
  message: string;
  result?: {
    project_id: string;
    node_count: number;
    edge_count: number;
    graph_id: string | null;
  } | null;
  error?: string | null;
}

export interface BuildGraphStartResponse {
  task_id: string;
  project_id?: string;
  graph_id?: string | null;
  reused?: boolean;
  resumed?: boolean;
  message?: string;
}

/** Start a background entity-relation graph build; returns the task metadata. */
export function buildGraph(projectId: string): Promise<BuildGraphStartResponse> {
  return apiData<BuildGraphStartResponse>("/api/graph/build", {
    method: "POST",
    json: { project_id: projectId },
  });
}

/** Poll a build task's progress/result. */
export function getBuildStatus(taskId: string): Promise<BuildTask> {
  return apiData<BuildTask>(`/api/graph/build/status/${taskId}`);
}

/** Fetch a project's extracted graph. Throws ApiError (404) when not built. */
export function getGraphData(projectId: string): Promise<ApiGraphData> {
  return apiData<ApiGraphData>(`/api/graph/data/${projectId}`);
}
