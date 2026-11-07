/**
 * Server-side access to the SRS for the agent's document tools.
 *
 * The report is looked up from the simulation bound to the request, never from
 * an id the model chooses. Editor changes are not saved to the backend, so the
 * editor's markdown, when the request carries it, replaces the compiled text.
 * Section helpers work on the raw markdown so a rewrite proposal can quote an
 * exact substring the editor can replace.
 */

import type { Diagram, DiagramTask, ReportDocument, ReportSummary } from "@/api/report";

import { BackendError, callBackend } from "./backend";
import { REPORT_ID_PATTERN } from "./config";
import type { AgentContext } from "./context";
import { REQ_ID_SOURCE } from "@/lib/report/review";

export type { Diagram, DiagramTask, ReportDocument };

/** Id of the report open in the editor, else the simulation's most recently active one. */
export async function currentReportId(context: AgentContext): Promise<string> {
  if (context.reportId) {
    // Only a report that belongs to the bound simulation may be used.
    const reports = await callBackend<ReportSummary[]>(
      `/api/report/by-simulation/${context.simulationId}/reports`,
    );
    if (reports.some((report) => report.report_id === context.reportId)) return context.reportId;
  }
  const summary = await callBackend<ReportSummary>(
    `/api/report/by-simulation/${context.simulationId}`,
  );
  if (!REPORT_ID_PATTERN.test(summary.report_id ?? "")) {
    throw new BackendError("The backend returned an invalid report id", 502);
  }
  return summary.report_id;
}

/** The SRS for the simulation in the request context, with the editor's text when sent. */
export async function loadReport(context: AgentContext): Promise<ReportDocument> {
  const reportId = await currentReportId(context);
  const report = await callBackend<ReportDocument>(`/api/report/${reportId}`);
  return context.srsMarkdown ? { ...report, markdown_content: context.srsMarkdown } : report;
}

export interface SrsHeading {
  level: number;
  title: string;
  /** Offset of the heading line. */
  start: number;
  /** Offset right after the heading line. */
  bodyStart: number;
}

export interface SrsSection {
  heading: SrsHeading;
  /** Trimmed body under the heading: an exact substring of the markdown. */
  body: string;
}

const HEADING_LINE = /^(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$/;

/** ATX headings outside fenced code blocks, in document order. */
export function parseHeadings(markdown: string): SrsHeading[] {
  const headings: SrsHeading[] = [];
  let offset = 0;
  let inFence = false;

  for (const line of markdown.split("\n")) {
    const lineEnd = offset + line.length;
    if (/^\s*(```|~~~)/.test(line)) inFence = !inFence;
    const match = inFence ? null : HEADING_LINE.exec(line.replace(/\r$/, ""));
    if (match) {
      headings.push({
        level: match[1].length,
        title: match[2].trim(),
        start: offset,
        bodyStart: Math.min(lineEnd + 1, markdown.length),
      });
    }
    offset = lineEnd + 1;
  }
  return headings;
}

function normalizeTitle(text: string): string {
  return text
    .toLowerCase()
    .replace(/^#+\s*/, "")
    .replace(/^\d+(\.\d+)*\.?\s+/, "")
    .replace(/\s+/g, " ")
    .trim();
}

/** The section whose heading best matches `query` (exact, then contains). */
export function findSection(markdown: string, query: string): SrsSection | null {
  const headings = parseHeadings(markdown);
  const wanted = normalizeTitle(query);
  if (!wanted) return null;

  const index =
    [
      (title: string) => title === wanted,
      (title: string) => title.includes(wanted),
      (title: string) => title.length > 3 && wanted.includes(title),
    ]
      .map((matches) => headings.findIndex((h) => matches(normalizeTitle(h.title))))
      .find((found) => found >= 0) ?? -1;
  if (index < 0) return null;

  const heading = headings[index];
  const next = headings.slice(index + 1).find((h) => h.level <= heading.level);
  const raw = markdown.slice(heading.bodyStart, next ? next.start : markdown.length);
  return { heading, body: raw.trim() };
}

/** Requirement ids (`FR-001`, `NFR-002`, legacy `SRS-…-NNN`) mentioned in a passage, deduplicated. */
export function requirementIdsIn(text: string): string[] {
  return Array.from(new Set(text.match(new RegExp(REQ_ID_SOURCE, "g")) ?? []));
}
