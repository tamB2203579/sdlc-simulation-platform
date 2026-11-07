/**
 * Tools: read the SRS and propose rewrites of it.
 *
 * `read_srs` returns the outline or one section's markdown. `rewrite_srs` never
 * edits the document: it packages the model's wording as a proposal (original
 * passage + replacement) that the chat pane renders with an Apply button, so
 * the user stays the one who changes the SRS.
 */

import { tool } from "ai";
import { z } from "zod";

import { fitToBudget, truncateText } from "../budget";
import { AGENT_LIMITS } from "../config";
import type { AgentContext } from "../context";
import { findSection, loadReport, parseHeadings, requirementIdsIn } from "../srs-document";
import { describeError, optionalText } from "./shared";

/** Longest passage a single rewrite may replace (keeps proposals reviewable). */
const MAX_REWRITE_CHARS = 6_000;

export function readSrsTool(context: AgentContext) {
  return tool({
    description:
      "Read the SRS document as it currently reads in the editor. Without `section` it returns the outline (every heading with its level) " +
      "plus document metadata. With `section` (a heading title, or a requirement id such as FR-003 or NFR-001) it " +
      "returns that section's current markdown body verbatim. Call it before rewrite_srs when no passage is " +
      "selected, and copy passages from its output exactly.",
    inputSchema: z.object({
      section: optionalText(z.string().max(200)).describe(
        "Heading title or requirement id to read; omit to get the outline.",
      ),
    }),
    execute: async ({ section }) => {
      try {
        const report = await loadReport(context);
        const markdown = report.markdown_content ?? "";
        const headings = parseHeadings(markdown);

        if (!section) {
          return fitToBudget(
            {
              report_id: report.report_id,
              standard: report.standard,
              version: report.version,
              status: report.status,
              requirement_count: report.requirements?.length ?? 0,
              chars: markdown.length,
              outline: headings.map((h) => ({ level: h.level, title: h.title })),
            },
            AGENT_LIMITS.toolOutputChars.srs,
          );
        }

        const found = findSection(markdown, section);
        if (!found) {
          return fitToBudget(
            {
              error: `No heading matches "${section}".`,
              available_headings: headings.filter((h) => h.level <= 3).map((h) => h.title),
            },
            AGENT_LIMITS.toolOutputChars.srs,
          );
        }

        const budget = AGENT_LIMITS.toolOutputChars.srs - 500;
        return {
          title: found.heading.title,
          level: found.heading.level,
          chars: found.body.length,
          truncated: found.body.length > budget,
          markdown: truncateText(found.body, budget),
        };
      } catch (error) {
        return { error: describeError(error, "The SRS could not be read") };
      }
    },
  });
}

export function rewriteSrsTool(context: AgentContext) {
  return tool({
    description:
      "Propose a rewrite of part of the SRS. The user sees the original and your replacement side by side and " +
      "decides whether to apply it — nothing changes until they click Apply. Target, in priority order: " +
      "(1) `section`: replace the body under that heading; (2) `original`: an exact passage copied verbatim from " +
      "read_srs or from the selected passage; (3) neither: the passage the user selected in the editor. " +
      "`rewritten` must be complete markdown that replaces the target exactly, keeping every requirement id.",
    inputSchema: z.object({
      rewritten: z
        .string()
        .min(1)
        .describe("Replacement markdown for the whole target passage (not a diff, not a fragment)."),
      summary: optionalText(z.string().max(600)).describe(
        "One or two sentences: what changed and why.",
      ),
      section: optionalText(z.string().max(200)).describe(
        "Heading title (or requirement id) whose body should be replaced.",
      ),
      original: optionalText(z.string().max(MAX_REWRITE_CHARS)).describe(
        "Exact passage to replace, copied verbatim.",
      ),
    }),
    execute: async ({ rewritten, summary, section, original: quoted }) => {
      try {
        const selection = context.selection;
        const warnings: string[] = [];
        let scope: "section" | "passage" | "selection";
        let original: string;
        let sectionTitle: string | undefined;

        if (section) {
          const report = await loadReport(context);
          const found = findSection(report.markdown_content ?? "", section);
          if (!found) {
            return { error: `No heading matches "${section}". Call read_srs to see the outline.` };
          }
          if (!found.body) {
            return { error: `The section "${found.heading.title}" has no body to rewrite.` };
          }
          if (found.body.length > MAX_REWRITE_CHARS) {
            return {
              error:
                `The section "${found.heading.title}" is ${found.body.length} characters, above the ` +
                `${MAX_REWRITE_CHARS}-character limit. Target a subsection or an exact passage instead.`,
            };
          }
          scope = "section";
          original = found.body;
          sectionTitle = found.heading.title;
        } else if (quoted) {
          scope = "passage";
          original = quoted;
          if (quoted !== selection?.text) {
            const report = await loadReport(context).catch(() => null);
            if (report && !(report.markdown_content ?? "").includes(quoted)) {
              warnings.push(
                "The passage was not found verbatim in the current SRS; the user can only apply it if it matches the document.",
              );
            }
          }
        } else if (selection) {
          scope = "selection";
          original = selection.text;
        } else {
          return {
            error:
              "Nothing to rewrite: no passage is selected. Call read_srs, then pass `section` or an exact `original`.",
          };
        }

        const missing = requirementIdsIn(original).filter((id) => !rewritten.includes(id));
        if (missing.length) {
          warnings.push(`Requirement ids missing from the rewrite: ${missing.join(", ")}.`);
        }

        return {
          proposal: true,
          scope,
          ...(sectionTitle ? { section: sectionTitle } : {}),
          original,
          rewritten,
          summary: summary ?? "",
          missing_req_ids: missing,
          warnings,
          note: "Shown to the user as a proposal. It is NOT applied until the user clicks Apply.",
        };
      } catch (error) {
        return { error: describeError(error, "The rewrite could not be prepared") };
      }
    },
  });
}
