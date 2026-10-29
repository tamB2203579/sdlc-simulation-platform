/**
 * Tool: read the canonical requirement set.
 *
 * `GET /api/simulation/<id>/requirements` returns the whole normalised set —
 * 55 items and roughly 145 KB in the sample run — so it is never handed to the
 * model as-is. Filtering, projection and pagination happen here; only the
 * small result reaches the prompt.
 */

import { tool } from "ai";
import { z } from "zod";

import { callBackend } from "../backend";
import { trimFieldsToBudget, truncateText } from "../budget";
import { AGENT_LIMITS } from "../config";
import type { AgentContext } from "../context";
import { blankToUndefined, boundedInt, describeError, optionalText } from "./shared";

const REQUIREMENT_KINDS = [
  "functional",
  "quality",
  "constraint",
  "interface",
  "data",
] as const;

const REQUIREMENT_STATUSES = ["confirmed", "specified", "open"] as const;

interface RawAcceptanceCriterion {
  given?: string;
  when?: string;
  then?: string;
  source_rowids?: number[];
}

interface RawRequirement {
  id: string;
  thread_id: string;
  status: string;
  kind: string;
  statement: string;
  priority?: string;
  categories?: string[];
  rationale?: string;
  main_flow?: string[];
  interfaces?: Record<string, unknown>[];
  acceptance_criteria?: RawAcceptanceCriterion[];
  source_rowids?: number[];
  graph_node_ids?: string[];
}

interface RawThread {
  thread_id: string;
  post_id?: number;
  title?: string;
  agenda_topic?: string;
  status?: string;
  item_ids?: string[];
}

interface RequirementsFile {
  schema_version?: string;
  simulation_id?: string;
  project_id?: string;
  generated_at?: string;
  model?: string;
  project?: Record<string, unknown>;
  threads?: RawThread[];
  items?: RawRequirement[];
  open_items?: string[];
  stats?: Record<string, unknown>;
}

const STATEMENT_CHARS = 600;

const textSchema = z.string().max(200);

function projection(item: RawRequirement, detailed: boolean) {
  return {
    id: item.id,
    thread_id: item.thread_id,
    status: item.status,
    kind: item.kind,
    statement: truncateText(item.statement ?? "", STATEMENT_CHARS),
    priority: item.priority,
    categories: item.categories,
    acceptance_criteria: (item.acceptance_criteria ?? []).map((criterion) => ({
      given: criterion.given,
      when: criterion.when,
      then: criterion.then,
      source_rowids: criterion.source_rowids,
    })),
    source_rowids: item.source_rowids,
    graph_node_ids: item.graph_node_ids,
    // Only when the caller asked for specific ids: the long prose fields.
    ...(detailed
      ? {
          rationale: item.rationale ? truncateText(item.rationale, STATEMENT_CHARS) : undefined,
          main_flow: item.main_flow,
          interfaces: item.interfaces,
        }
      : {}),
  };
}

function matchesQuery(
  item: RawRequirement,
  needle: string,
  threadText: Map<string, string>,
): boolean {
  const haystack = [
    item.id,
    item.statement,
    item.thread_id,
    item.kind,
    item.status,
    threadText.get(item.thread_id) ?? "",
    ...(item.categories ?? []),
  ]
    .join(" ")
    .toLocaleLowerCase();
  return haystack.includes(needle);
}

export function requirementsTool(context: AgentContext) {
  return tool({
    description:
      "Read the canonical requirement set of the simulation: atomic requirements with their status " +
      "(confirmed / specified / open), kind, acceptance criteria and traceability rowids. " +
      "Use it to answer what is already specified, what is still open, and to cite a requirement as [Q:<id>]. " +
      "The meeting transcript is a different source — use lookup_meeting_transcript for what people said.",
    inputSchema: z.object({
      query: optionalText(textSchema).describe(
        "Case-insensitive substring over requirement id, statement, thread title and categories.",
      ),
      kind: optionalText(z.enum(REQUIREMENT_KINDS)),
      status: optionalText(z.enum(REQUIREMENT_STATUSES)),
      thread_id: optionalText(z.string().max(40)).describe(
        'Requirement thread, e.g. "T-3".',
      ),
      ids: optionalText(z.array(z.string().max(40)).max(20)),
      include: z.preprocess(
        blankToUndefined,
        z.enum(["items", "threads", "stats", "project"]).default("items"),
      ),
      limit: boundedInt(1, 20, 8),
      offset: boundedInt(0, 10_000, 0),
    }),
    execute: async ({ query, kind, status, thread_id, ids, include, limit, offset }) => {
      try {
        const file = await callBackend<RequirementsFile>(
          `/api/simulation/${context.simulationId}/requirements`,
        );

        const allItems = file.items ?? [];

        if (include === "threads") {
          const threads = (file.threads ?? []).map((thread) => ({
            thread_id: thread.thread_id,
            post_id: thread.post_id,
            title: thread.title,
            agenda_topic: thread.agenda_topic,
            status: thread.status,
            item_ids: thread.item_ids,
          }));
          return trimFieldsToBudget(
            { total: threads.length, threads },
            ["threads"],
            AGENT_LIMITS.toolOutputChars.requirements,
          );
        }

        if (include === "stats") {
          return {
            stats: file.stats ?? {},
            open_items: file.open_items ?? [],
            generated_at: file.generated_at,
            schema_version: file.schema_version,
          };
        }

        if (include === "project") {
          return {
            project: file.project ?? {},
            generated_at: file.generated_at,
            model: file.model,
          };
        }

        const idSet = ids?.length ? new Set(ids.map((id) => id.toUpperCase())) : null;
        const needle = query?.toLocaleLowerCase();
        const threadText = new Map(
          (file.threads ?? []).map((thread) => [
            thread.thread_id,
            `${thread.title ?? ""} ${thread.agenda_topic ?? ""}`,
          ]),
        );

        const matched = allItems.filter((item) => {
          if (idSet && !idSet.has(item.id.toUpperCase())) return false;
          if (kind && item.kind !== kind) return false;
          if (status && item.status !== status) return false;
          if (thread_id && item.thread_id !== thread_id) return false;
          if (needle && !matchesQuery(item, needle, threadText)) return false;
          return true;
        });

        const page = matched.slice(offset, offset + limit);
        const detailed = Boolean(ids?.length);
        const nextOffset = offset + page.length;

        const payload = {
          total: allItems.length,
          matched: matched.length,
          returned: page.length,
          offset,
          has_more: nextOffset < matched.length,
          next_offset: nextOffset < matched.length ? nextOffset : undefined,
          items: page.map((item) => projection(item, detailed)),
        };

        const trimmed = trimFieldsToBudget(
          payload,
          ["items"],
          AGENT_LIMITS.toolOutputChars.requirements,
        );

        // Trimming may drop the tail of the page; keep the counts honest.
        if (trimmed.truncated) {
          const kept = trimmed.items.length;
          const next = offset + kept;
          trimmed.returned = kept;
          trimmed.has_more = next < matched.length;
          trimmed.next_offset = next < matched.length ? next : undefined;
        }

        return trimmed;
      } catch (error) {
        return {
          error: describeError(error, "The requirement set could not be read"),
        };
      }
    },
  });
}
