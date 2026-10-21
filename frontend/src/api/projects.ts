/**
 * Project + ontology endpoints (Step 1: ingestion + ontology generation).
 *
 * Backend contract (file-based persistence):
 *   POST   /api/graph/ontology/generate  → create project, extract text, generate ontology
 *   GET    /api/graph/project/:id         → project metadata/status
 *   GET    /api/graph/project/list        → all projects
 *   DELETE /api/graph/project/:id         → delete a project
 * Responses are wrapped in a { success, data } envelope which is unwrapped here.
 */

import { apiData, apiFetch } from "@/api/client";
import type { CreateProjectInput, Project } from "@/lib/types";

/**
 * Create a new project from a text brief and uploaded documents, generating
 * its ontology. The brief maps to the backend's `simulation_requirement`.
 */
export function createProject({
  description,
  files,
}: CreateProjectInput): Promise<Project> {
  const form = new FormData();
  form.append("simulation_requirement", description);
  for (const file of files) {
    form.append("files", file);
  }
  return apiData<Project>("/api/graph/ontology/generate", {
    method: "POST",
    formData: form,
  });
}

/** Fetch a single project's metadata and status. */
export function getProject(projectId: string): Promise<Project> {
  return apiData<Project>(`/api/graph/project/${projectId}`);
}

/** Delete a project and its files. */
export async function deleteProject(projectId: string): Promise<void> {
  await apiFetch<unknown>(`/api/graph/project/${projectId}`, {
    method: "DELETE",
  });
}
