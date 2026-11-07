/**
 * Report types and diagram endpoints (SRS document, design diagrams, export).
 *
 * Compilation is asynchronous: `generateReport` starts it and returns at once,
 * then `getReportRealtime` is polled for progress and the document so far.
 */

import { apiData, apiFetch } from "@/api/client";
import { API_BASE_URL } from "@/lib/constants";

export type ReportStandard = "nasa" | "ieee" | "agile";
export type ReportStatus = "generating" | "completed" | "failed";
export type DiagramType =
  | "use_case"
  | "architecture"
  | "sequence"
  | "class"
  | "activity"
  | "state"
  | "component"
  | "deployment"
  | "er";
export type ExportFormat = "md" | "pdf" | "docx" | "drawio" | "zip";

/** One entry of the SRS outline, derived from the document headings. */
export interface ReportSection {
  title: string;
  anchor: string;
  level: 1 | 2;
  children?: ReportSection[];
}

/** A grounded requirement record; the two-way graph sync maps these to nodes. */
export interface ReportRequirement {
  req_id: string;
  canonical_id?: string;
  thread_id?: string;
  /** Other threads merged into this requirement by cross-thread deduplication. */
  related_thread_ids?: string[];
  /** Functional subsystem the id was allocated under (SEARCH, SCHEDULE, BOOK, PAY, GROUP, SYNC, or the domain). */
  subsystem?: string;
  status?: string;
  kind?: string;
  /** 3–8 word capability name rendered as the requirement heading. */
  title?: string;
  statement?: string;
  categories?: string[];
  rationale?: string;
  actors?: string[];
  priority?: string;
  /** Knowledge-graph node ids this requirement is grounded in. */
  graph_node_ids?: string[];
  source_rowids?: number[];
  [key: string]: unknown;
}

export interface ReportRtmRow {
  req_id: string;
  canonical_id?: string;
  graph_node_ids?: string[];
  [key: string]: unknown;
}

export interface ReportDocument {
  report_id: string;
  simulation_id?: string;
  project_id?: string;
  graph_id?: string;
  standard: ReportStandard;
  status: ReportStatus;
  version: number;
  updated_at?: string;
  markdown_content: string;
  sections: ReportSection[];
  requirements: ReportRequirement[];
  rtm: ReportRtmRow[];
  open_items?: Record<string, unknown>[];
  /** Set by a manual save: requirement ids the text and the requirement records no longer share. */
  traceability_drift?: { missing_req_ids: string[]; unknown_req_ids: string[] };
  error?: string | null;
}

/** The streaming view while a report is compiling. */
export interface ReportRealtime {
  report_id: string;
  simulation_id: string;
  status: ReportStatus;
  current_stage?: string | null;
  progress: number;
  is_generating: boolean;
  error?: string | null;
  standard: ReportStandard;
  version: number;
  updated_at?: string;
  content_updated_at?: string | null;
  markdown_content: string;
  sections: ReportSection[];
  requirements: ReportRequirement[];
}

/** One entry of the SRS version history (metadata only). */
export interface ReportVersionInfo {
  version: number;
  /** "compiled" for the generator's output, "edited" for a save from the editor. */
  source: "compiled" | "edited";
  saved_at: string | null;
  chars: number;
  is_current: boolean;
}

export interface ReportSummary {
  report_id: string;
  simulation_id: string;
  status: ReportStatus;
  standard: ReportStandard;
  version: number;
  updated_at?: string;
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

/** Latest report metadata for a simulation, used to link diagrams and export. */
export function getReportBySimulation(simId: string): Promise<ReportSummary> {
  return apiData<ReportSummary>(`/api/report/by-simulation/${simId}`);
}

/** One report per SRS standard for a simulation, most recently active first. */
export function listSimulationReports(simId: string): Promise<ReportSummary[]> {
  return apiData<ReportSummary[]>(`/api/report/by-simulation/${simId}/reports`);
}

/** Result of starting a compile; `replaced` when the standard's existing report is recompiled. */
export interface ReportGenerateStart {
  report_id: string;
  task_id: string;
  status: ReportStatus;
  standard: ReportStandard;
  version: number;
  replaced: boolean;
}

/**
 * Compile the SRS of one standard for a finished simulation. Each standard has
 * one report: a new standard creates it, the same standard recompiles it and
 * keeps the previous text as a version.
 */
export function generateReport(
  simulationId: string,
  standard: ReportStandard,
): Promise<ReportGenerateStart> {
  return apiData(`/api/report/generate`, {
    method: "POST",
    json: { simulation_id: simulationId, standard },
  });
}

/** Compilation progress plus the document written so far. */
export function getReportRealtime(reportId: string): Promise<ReportRealtime> {
  return apiData<ReportRealtime>(`/api/report/${reportId}/realtime`);
}

/** Full report document (current version): markdown, sections, requirements, rtm. */
export function getReport(reportId: string): Promise<ReportDocument> {
  return apiData<ReportDocument>(`/api/report/${reportId}`);
}

/**
 * Save edited markdown as a new version. `baseVersion` is the version the edit
 * started from; the backend answers 409 with `current_version` when it is stale.
 */
export function saveReport(
  reportId: string,
  markdown: string,
  baseVersion: number,
): Promise<ReportDocument> {
  return apiData<ReportDocument>(`/api/report/${reportId}`, {
    method: "PUT",
    json: { markdown_content: markdown, base_version: baseVersion },
  });
}

/** Every saved version of the SRS, newest first. */
export function listReportVersions(reportId: string): Promise<ReportVersionInfo[]> {
  return apiData<ReportVersionInfo[]>(`/api/report/${reportId}/versions`);
}

/** The SRS document as it was at one saved version. */
export function getReportVersion(reportId: string, version: number): Promise<ReportDocument> {
  return apiData<ReportDocument>(`/api/report/${reportId}/versions/${version}`);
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

/** Permanently delete one diagram from a report. */
export async function deleteDiagram(reportId: string, diagramId: string): Promise<void> {
  await apiData<unknown>(`/api/report/${reportId}/diagrams/${diagramId}`, { method: "DELETE" });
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

// --- Review & sign-off (step 5) -------------------------------------------

export type RequirementReviewStatus = "pending" | "approved" | "rejected" | "needs_change";
export type ReportReviewStatus = "draft" | "in_review" | "approved";

export interface ReviewComment {
  text: string;
  author: string;
  at: string;
}

export interface RequirementReview {
  req_id: string;
  statement?: string;
  status: RequirementReviewStatus;
  comments: ReviewComment[];
}

/** Review state reconciled against the current requirements. */
export interface ReviewState {
  review_status: ReportReviewStatus;
  submitted_at: string | null;
  approved_at: string | null;
  approved_version: number | null;
  approved_by: string | null;
  total: number;
  counts: Record<RequirementReviewStatus, number>;
  requirements: RequirementReview[];
}

export interface VerificationFinding {
  code: string;
  severity: "error" | "warning" | string;
  message: string;
  req_id?: string | null;
}

export interface Verification {
  version: number;
  metrics: { error_count?: number; [key: string]: unknown };
  findings: VerificationFinding[];
  generated_at?: string;
}

export function getReviews(reportId: string): Promise<ReviewState> {
  return apiData<ReviewState>(`/api/report/${reportId}/reviews`);
}

/** Set one requirement's status; `baseVersion` stale → 409 with `current_version`. */
export function reviewRequirement(
  reportId: string,
  reqId: string,
  status: RequirementReviewStatus,
  baseVersion: number,
  comment?: string,
): Promise<ReviewState> {
  return apiData<ReviewState>(`/api/report/${reportId}/requirements/${reqId}/review`, {
    method: "PUT",
    json: { status, base_version: baseVersion, ...(comment ? { comment } : {}) },
  });
}

export function submitReview(reportId: string): Promise<ReviewState> {
  return apiData<ReviewState>(`/api/report/${reportId}/submit-review`, { method: "POST" });
}

/** Baseline the SRS: every requirement approved and a clean verification of this version. */
export function approveReport(reportId: string, baseVersion: number): Promise<ReviewState> {
  return apiData<ReviewState>(`/api/report/${reportId}/approve`, {
    method: "POST",
    json: { base_version: baseVersion },
  });
}

export function startVerification(reportId: string): Promise<{ task_id: string }> {
  return apiData(`/api/report/${reportId}/verify`, { method: "POST" });
}

export function verificationStatus(reportId: string, taskId: string): Promise<DiagramTask> {
  return apiData<DiagramTask>(`/api/report/${reportId}/verify/status`, {
    method: "POST",
    json: { task_id: taskId },
  });
}

/** Stored verification of the current version, or null when never run. */
export function getVerification(reportId: string): Promise<Verification | null> {
  return apiFetch<{ data?: Verification | null }>(`/api/report/${reportId}/verify`).then(
    (body) => body.data ?? null,
  );
}

// --- Acceptance test cases (step 5) ---------------------------------------

export type TestCaseMethod = "test" | "demonstration" | "inspection" | "analysis";

export interface TestCase {
  case_id: string;
  req_id: string;
  method: TestCaseMethod | string;
  preconditions: string;
  test_data: string;
  steps: string;
  expected_result: string;
  source: "generated" | "edited" | string;
  updated_at?: string;
}

/** Acceptance test suite of the current version: every case, plus the case ids per requirement. */
export interface TestSuite {
  version: number;
  total: number;
  cases: TestCase[];
  by_requirement: Record<string, string[]>;
}

export function generateTestCases(reportId: string): Promise<{ task_id: string; version: number }> {
  return apiData(`/api/report/${reportId}/test-cases/generate`, { method: "POST" });
}

export function testCaseStatus(reportId: string, taskId: string): Promise<DiagramTask> {
  return apiData<DiagramTask>(`/api/report/${reportId}/test-cases/generate/status`, {
    method: "POST",
    json: { task_id: taskId },
  });
}

/** Stored acceptance test suite of the current version, or null when never generated. */
export function getTestCases(reportId: string): Promise<TestSuite | null> {
  return apiFetch<{ data?: TestSuite | null }>(`/api/report/${reportId}/test-cases`).then(
    (body) => body.data ?? null,
  );
}

/** Edit one generated test case; `baseVersion` stale → 409 with `current_version`. */
export function updateTestCase(
  reportId: string,
  caseId: string,
  patch: Partial<Pick<TestCase, "method" | "preconditions" | "test_data" | "steps" | "expected_result">>,
  baseVersion: number,
): Promise<TestSuite> {
  return apiData<TestSuite>(`/api/report/${reportId}/test-cases/${caseId}`, {
    method: "PUT",
    json: { ...patch, base_version: baseVersion },
  });
}
