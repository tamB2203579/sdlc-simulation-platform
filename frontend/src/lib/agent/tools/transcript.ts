/** Tool: verbatim meeting statements and evidence, the `[R:<rowid>]` anchors the report cites. */

import { tool } from "ai";
import { z } from "zod";

import { callBackend } from "../backend";
import { trimFieldsToBudget, truncateText } from "../budget";
import { AGENT_LIMITS } from "../config";
import type { AgentContext } from "../context";
import { blankIdToUndefined, boundedInt, describeError, optionalText } from "./shared";

export const SRS_ACTIONS = [
  "propose_requirement",
  "clarify_question",
  "elaborate_detail",
  "assert_constraint",
  "challenge_assumption",
  "synthesize_spec",
  "confirm_spec",
] as const;


interface RawUtterance {
  rowid: number;
  agent_id: number;
  speaker: string;
  role: string;
  role_group?: string | null;
  action: string;
  content: string;
  post_id: number | null;
  evidence: string;
  evidence_verified: boolean | null;
  round?: number;
  closing?: boolean;
}

interface TranscriptToolResponse {
  simulation_id: string;
  filters: Record<string, unknown>;
  total: number;
  returned: number;
  limit: number;
  offset: number;
  utterances: RawUtterance[];
}

/** An SRS requirement id such as FR-019 or NFR-003. */
const SRS_ID = /\b[A-Z]{2,4}-\d{1,4}\b/;

/** A single turn longer than this is cut; the anchor and the gist stay intact. */
const CONTENT_CHARS = 1_500;
const EVIDENCE_CHARS = 600;

function compactUtterance(utterance: RawUtterance) {
  const contentTruncated = utterance.content.length > CONTENT_CHARS;
  const evidenceTruncated = utterance.evidence.length > EVIDENCE_CHARS;
  return {
    rowid: utterance.rowid,
    speaker: utterance.speaker,
    role: utterance.role_group || utterance.role,
    action: utterance.action,
    post_id: utterance.post_id,
    round: utterance.round,
    content: truncateText(utterance.content, CONTENT_CHARS),
    evidence: truncateText(utterance.evidence, EVIDENCE_CHARS),
    evidence_verified: utterance.evidence_verified,
    ...(contentTruncated || evidenceTruncated ? { cut: true } : {}),
  };
}

export function transcriptTool(context: AgentContext) {
  return tool({
    description:
      "Read verbatim statements from the simulation meeting: who said what, in which round, with the evidence they quoted. " +
      "Filter by participant role (as get_simulation_overview lists them), by action (propose_requirement, assert_constraint, confirm_spec, …), " +
      "by requirement thread (post_id), or by a case-insensitive text query. " +
      "SRS ids such as FR-019 never appear in the meeting: to read what was said about a requirement, pass the " +
      "post_id of its thread (thread_id T-4 → post_id 4, from lookup_requirements). " +
      "Use this for anything about what was said, agreed, rejected or left unanswered.",
    inputSchema: z.object({
      query: optionalText(z.string().max(200)).describe(
        "Text over statement, evidence and requirement text; the exact phrase first, else any of its words.",
      ),
      // The backend validates role names and aliases, so new roles need no change here.
      roles: optionalText(z.array(z.string().min(1).max(60)).max(10)),
      actions: optionalText(z.array(z.enum(SRS_ACTIONS)).max(7)),
      post_id: z.preprocess(
        blankIdToUndefined,
        z.number().int().positive().optional(),
      ),
      limit: boundedInt(1, 100, 30),
      offset: boundedInt(0, 10_000, 0),
    }),
    execute: async ({ query, roles, actions, post_id, limit, offset }) => {
      try {
        const data = await callBackend<TranscriptToolResponse>(
          "/api/agent/tools/lookup_meeting_transcript",
          {
            method: "POST",
            json: {
              simulation_id: context.simulationId,
              ...(query ? { query } : {}),
              ...(roles?.length ? { roles } : {}),
              ...(actions?.length ? { actions } : {}),
              ...(post_id ? { post_id } : {}),
              limit,
              offset,
            },
          },
        );

        const nextOffset = offset + data.returned;
        const payload = {
          total: data.total,
          returned: data.returned,
          offset: data.offset,
          has_more: nextOffset < data.total,
          next_offset: nextOffset < data.total ? nextOffset : undefined,
          utterances: data.utterances.map(compactUtterance),
          // An empty search by requirement id is the common miss: point the model at the thread instead.
          ...(data.total === 0 && query && SRS_ID.test(query)
            ? {
                hint:
                  "SRS ids are not in the meeting transcript. Look the requirement up with lookup_requirements, " +
                  "then call this tool with post_id = the number of its thread_id (T-4 → 4).",
              }
            : {}),
        };

        const trimmed = trimFieldsToBudget(
          payload,
          ["utterances"],
          AGENT_LIMITS.toolOutputChars.transcript,
        );

        // Trimming may drop the tail of the page; keep the counts honest.
        if (trimmed.truncated) {
          const kept = trimmed.utterances.length;
          const next = offset + kept;
          trimmed.returned = kept;
          trimmed.has_more = next < data.total;
          trimmed.next_offset = next < data.total ? next : undefined;
        }

        return trimmed;
      } catch (error) {
        return {
          error: describeError(error, "The meeting transcript could not be read"),
        };
      }
    },
  });
}
