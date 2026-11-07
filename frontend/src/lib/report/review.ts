/**
 * Pure helpers for the review & sign-off step: which requirements a chapter
 * holds and what review status the chapter rolls up to.
 */

import type { ReportRequirement, RequirementReviewStatus } from "@/api/report";

/**
 * A requirement id: per kind (`FR-001`, `NFR-001`, `IF-`, `DR-`, `CON-`), or the legacy
 * `SRS-<DOMAIN>-001` of reports compiled before. Mirrors `REQ_ID_PATTERN` in the backend's identifiers.py.
 */
export const REQ_ID_SOURCE = String.raw`\b(?:SRS-[A-Z0-9]+|NFR|FR|IF|DR|CON)-\d{3,}\b`;

/** Requirement ids as written in the SRS, bracketed: `[FR-001]`. */
export const REQ_ID_PATTERN = new RegExp(String.raw`\[(${REQ_ID_SOURCE})\]`, "g");

/** Distinct requirement ids in a piece of markdown, in reading order. */
export function reqIdsIn(markdown: string): string[] {
  const ids = Array.from(markdown.matchAll(new RegExp(REQ_ID_PATTERN.source, "g")), (m) => m[1]);
  return Array.from(new Set(ids));
}

/** Chapter status shown in the outline; `null` for chapters with no requirements. */
export type SectionReviewStatus = RequirementReviewStatus | "in_review";

export function sectionStatus(statuses: RequirementReviewStatus[]): SectionReviewStatus | null {
  if (statuses.length === 0) return null;
  if (statuses.includes("rejected")) return "rejected";
  if (statuses.includes("needs_change")) return "needs_change";
  if (statuses.every((s) => s === "approved")) return "approved";
  if (statuses.some((s) => s === "approved")) return "in_review";
  return "pending";
}

/** The meeting post id behind a requirement thread id such as `T-12`. */
export function postIdOf(threadId: string | undefined): number | null {
  const match = /(\d+)$/.exec(threadId ?? "");
  return match ? Number(match[1]) : null;
}

/**
 * The markdown block of one requirement: its `#### [ID] …` heading line down to
 * the next heading, trimmed. `null` when the id has no heading of its own.
 */
export function requirementBlock(markdown: string, reqId: string): string | null {
  const lines = markdown.split("\n");
  const start = lines.findIndex((line) => /^#{1,6}\s/.test(line) && line.includes(`[${reqId}]`));
  if (start < 0) return null;
  let end = start + 1;
  while (end < lines.length && !/^#{1,6}\s/.test(lines[end])) end += 1;
  return lines.slice(start, end).join("\n").trim();
}

/** The first unused id in a requirement's series, e.g. `FR-077` after `FR-076`, for split-off requirements. */
export function nextFreeId(reqId: string, requirements: Pick<ReportRequirement, "req_id">[]): string {
  const prefix = reqId.replace(/\d+$/, "");
  let max = 0;
  for (const { req_id } of requirements) {
    if (req_id.startsWith(prefix)) max = Math.max(max, Number(req_id.slice(prefix.length)) || 0);
  }
  return `${prefix}${String(max + 1).padStart(3, "0")}`;
}
