/**
 * Project + graph endpoints.
 *
 * NOTE: these call the backend REST API that is delivered in TS-04/TS-08:
 *   POST   /api/projects                 → create project from brief + files
 *   GET    /api/projects/:id             → project metadata/status
 *   GET    /api/projects/:id/graph       → { nodes, edges }
 * The client is written against that contract so the UI can be built against
 * it; it will light up as soon as the endpoints exist.
 */

import { apiFetch } from "@/api/client";
import type { CreateProjectInput, GraphData, Project } from "@/lib/types";

/** Create a new project from a text brief and optional uploaded documents. */
export function createProject({
  description,
  files,
}: CreateProjectInput): Promise<Project> {
  const form = new FormData();
  form.append("description", description);
  for (const file of files) {
    form.append("files", file);
  }
  return apiFetch<Project>("/api/projects", {
    method: "POST",
    formData: form,
  });
}

/** Fetch a single project's metadata and status. */
export function getProject(projectId: string): Promise<Project> {
  return apiFetch<Project>(`/api/projects/${projectId}`);
}

/** Fetch the knowledge-graph nodes and edges for a project. */
export function getProjectGraph(projectId: string): Promise<GraphData> {
  return apiFetch<GraphData>(`/api/projects/${projectId}/graph`);
}
