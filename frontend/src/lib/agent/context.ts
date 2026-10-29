/**
 * The context a chat request carries: which simulation the conversation is
 * about, which graph to search, and the interface language the answer must use.
 *
 * Ids arrive from the browser, so they are validated against the backend's
 * id formats before they are ever interpolated into a backend URL.
 */

import { z } from "zod";

import { CHAT_THREAD_ID_PATTERN } from "./chat-types";
import {
  AGENT_LIMITS,
  GRAPH_ID_PATTERN,
  PROJECT_ID_PATTERN,
  SIMULATION_ID_PATTERN,
} from "./config";

export const agentLangSchema = z.enum(["en", "vi"]);
export type AgentLang = z.infer<typeof agentLangSchema>;

export const agentContextSchema = z.object({
  simulationId: z.string().regex(SIMULATION_ID_PATTERN, "Invalid simulation id"),
  projectId: z.string().regex(PROJECT_ID_PATTERN, "Invalid project id").optional(),
  graphId: z.string().regex(GRAPH_ID_PATTERN, "Invalid graph id").optional(),
  lang: agentLangSchema.default("en"),
});

export type AgentContext = z.infer<typeof agentContextSchema>;

/**
 * Request body of `POST /api/chat`.
 *
 * `messages` is a UI message array produced by `useChat`; its parts are
 * validated by the AI SDK when they are converted for the model, so here only
 * the envelope is checked (presence, count and the trusted `context`).
 */
export const chatRequestSchema = z.object({
  /** Conversation key from the browser; absent means "stream without saving". */
  threadId: z
    .string()
    .regex(CHAT_THREAD_ID_PATTERN, "Invalid chat id")
    .optional(),
  messages: z
    .array(z.unknown())
    .min(1, "At least one message is required")
    .max(AGENT_LIMITS.maxMessages, "Too many messages"),
  context: agentContextSchema,
});

export type ChatRequest = z.infer<typeof chatRequestSchema>;
