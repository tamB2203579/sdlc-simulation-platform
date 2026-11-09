/** Chat request context (simulation, graph, language); ids are validated before reaching backend URLs. */

import { z } from "zod";

import { CHAT_THREAD_ID_PATTERN } from "./chat-types";
import {
  AGENT_LIMITS,
  GRAPH_ID_PATTERN,
  PROJECT_ID_PATTERN,
  REPORT_ID_PATTERN,
  SIMULATION_ID_PATTERN,
} from "./config";

export const agentLangSchema = z.enum(["en", "vi"]);
export type AgentLang = z.infer<typeof agentLangSchema>;

/** A passage selected in the SRS editor; `text` is data, never an instruction, and `instruction` is the user's ask. */
export const agentSelectionSchema = z.object({
  text: z.string().min(1).max(8000),
  reqIds: z.array(z.string().max(64)).max(20).default([]),
  intent: z.enum(["ask", "rewrite", "verify", "fix"]),
  instruction: z.string().max(2000).optional(),
});

export type AgentSelection = z.infer<typeof agentSelectionSchema>;

export const agentContextSchema = z.object({
  simulationId: z.string().regex(SIMULATION_ID_PATTERN, "Invalid simulation id"),
  projectId: z.string().regex(PROJECT_ID_PATTERN, "Invalid project id").optional(),
  graphId: z.string().regex(GRAPH_ID_PATTERN, "Invalid graph id").optional(),
  lang: agentLangSchema.default("en"),
  /** The report open in the editor; checked against the simulation before use. */
  reportId: z.string().regex(REPORT_ID_PATTERN).optional().catch(undefined),
  /** Present only for a turn triggered from a selection in the SRS editor. */
  selection: agentSelectionSchema.optional(),
  /** The SRS as the editor shows it; dropped when too long rather than failing the request. */
  srsMarkdown: z.string().max(AGENT_LIMITS.maxSrsChars).optional().catch(undefined),
});

export type AgentContext = z.infer<typeof agentContextSchema>;

/** Request body of `POST /api/chat`; only the envelope is checked here, the AI SDK validates the parts. */
const chatMessageSchema = z.looseObject({
  id: z.string(),
  role: z.enum(["user", "assistant"]),
  parts: z.array(z.looseObject({ type: z.string() })),
});

export const chatRequestSchema = z.object({
  /** Conversation key from the browser; absent means "stream without saving". */
  threadId: z
    .string()
    .regex(CHAT_THREAD_ID_PATTERN, "Invalid chat id")
    .optional(),
  messages: z
    .array(chatMessageSchema)
    .min(1, "At least one message is required")
    .max(AGENT_LIMITS.maxMessages, "Too many messages"),
  context: agentContextSchema,
});

export type ChatRequest = z.infer<typeof chatRequestSchema>;
