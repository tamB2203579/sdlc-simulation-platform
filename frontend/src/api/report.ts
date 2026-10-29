/**
 * Report endpoints (Step 4: SRS document, design diagrams, export).
 *
 *   GET  /api/report/by-simulation/:simId          → latest report for a simulation
 *   POST /api/report/generate                       → start SRS compilation
 *   GET  /api/report/:id/realtime                   → streaming compile progress
 *   GET  /api/report/:id                            → full report document
 *   GET  /api/report/:id/diagrams                   → design diagrams
 *   POST /api/report/:id/diagrams/generate          → generate/redraw one diagram
 *   POST /api/report/:id/diagrams/generate/status   → poll a diagram task
 *   PUT  /api/report/:id/diagrams/:diagramId        → save Draw.io/SVG edits
 *   GET  /api/report/:id/export?format=...          → download a format
 * All wrap the backend's { success, data } envelope, except the export download URL.
 */

import { apiData } from "@/api/client";
import { API_BASE_URL } from "@/lib/constants";

export type ReportStandard = "nasa" | "ieee" | "agile";
export type ReportStatus = "generating" | "completed" | "failed";
export type DiagramType = "use_case" | "architecture" | "sequence";
export type ExportFormat = "md" | "pdf" | "docx" | "drawio" | "zip";

export interface ReportSummary {
  report_id: string;
  simulation_id: string;
  status: ReportStatus;
  standard: ReportStandard;
  version: number;
}

export interface Diagram {
  diagram_id: string;
  report_id: string;
  type: DiagramType;
  /** Diagram source language: "plantuml" for use-case (real UML), "mermaid" otherwise. */
  format?: "mermaid" | "plantuml";
  title: string;
  /** Source code in `format` (the field keeps the name `mermaid` for back-compat). */
  mermaid: string;
  drawio_xml: string;
  svg: string;
  png: string;
  linked_req_ids: string[];
  updated_at?: string;
}

export interface DiagramTask {
  task_id: string;
  status: "pending" | "processing" | "completed" | "failed";
  progress: number;
  message?: string;
  error?: string | null;
  result?: { diagram_id?: string; type?: string } | null;
}

/** Latest report for a simulation, or throws ApiError(404) when none exists yet. */
export function getReportBySimulation(simId: string): Promise<ReportSummary> {
  return apiData<ReportSummary>(`/api/report/by-simulation/${simId}`);
}

/** Start compiling the SRS for a finished simulation. */
export function generateReport(
  simId: string,
  standard: ReportStandard = "nasa",
): Promise<{ report_id: string; task_id: string; status: ReportStatus }> {
  return apiData(`/api/report/generate`, {
    method: "POST",
    json: { simulation_id: simId, standard },
  });
}

export function listDiagrams(reportId: string): Promise<Diagram[]> {
  return apiData<Diagram[]>(`/api/report/${reportId}/diagrams`);
}

/** Generate (or redraw) one diagram type; returns the async task to poll. */
export function generateDiagram(
  reportId: string,
  type: DiagramType,
): Promise<{ task_id: string; type: DiagramType }> {
  return apiData(`/api/report/${reportId}/diagrams/generate`, {
    method: "POST",
    json: { type },
  });
}

export function diagramTaskStatus(reportId: string, taskId: string): Promise<DiagramTask> {
  return apiData<DiagramTask>(`/api/report/${reportId}/diagrams/generate/status`, {
    method: "POST",
    json: { task_id: taskId },
  });
}

/** Save edits to a diagram (Draw.io XML + rendered svg/png, or an edited Mermaid source). */
export function updateDiagram(
  reportId: string,
  diagramId: string,
  patch: Partial<Pick<Diagram, "mermaid" | "drawio_xml" | "svg" | "png" | "title" | "linked_req_ids">>,
): Promise<Diagram> {
  return apiData<Diagram>(`/api/report/${reportId}/diagrams/${diagramId}`, {
    method: "PUT",
    json: patch,
  });
}

/** Direct download URL for an export format (the browser downloads it). */
export function exportUrl(
  reportId: string,
  format: ExportFormat,
  opts: { version?: number; diagramId?: string } = {},
): string {
  const params = new URLSearchParams({ format });
  if (opts.version) params.set("version", String(opts.version));
  if (opts.diagramId) params.set("diagram_id", opts.diagramId);
  return `${API_BASE_URL}/api/report/${reportId}/export?${params.toString()}`;
}
