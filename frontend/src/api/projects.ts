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

import { apiFetch, ApiError } from "@/api/client";
import type { CreateProjectInput, Project } from "@/lib/types";

/** Backend { success, data } response envelope. */
interface ApiEnvelope<T> {
  success: boolean;
  data?: T;
  error?: string;
}

/** Unwrap a { success, data } envelope, throwing ApiError on failure. */
function unwrap<T>(envelope: ApiEnvelope<T>): T {
  if (!envelope.success || envelope.data === undefined) {
    throw new ApiError(envelope.error || "Request failed", 0, envelope);
  }
  return envelope.data;
}

/**
 * Create a new project from a text brief and uploaded documents, generating
 * its ontology. The brief maps to the backend's `simulation_requirement`.
 */
export async function createProject({
  description,
  files,
}: CreateProjectInput): Promise<Project> {
  const form = new FormData();
  form.append("simulation_requirement", description);
  for (const file of files) {
    form.append("files", file);
  }
  const envelope = await apiFetch<ApiEnvelope<Project>>(
    "/api/graph/ontology/generate",
    { method: "POST", formData: form },
  );
  return unwrap(envelope);
}

/** Fetch a single project's metadata and status. */
export async function getProject(projectId: string): Promise<Project> {
  const envelope = await apiFetch<ApiEnvelope<Project>>(
    `/api/graph/project/${projectId}`,
  );
  return unwrap(envelope);
}

/** Delete a project and its files. */
export async function deleteProject(projectId: string): Promise<void> {
  await apiFetch<ApiEnvelope<unknown>>(`/api/graph/project/${projectId}`, {
    method: "DELETE",
  });
}
