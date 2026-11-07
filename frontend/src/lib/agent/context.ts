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
  REPORT_ID_PATTERN,
  SIMULATION_ID_PATTERN,
} from "./config";

export const agentLangSchema = z.enum(["en", "vi"]);
export type AgentLang = z.infer<typeof agentLangSchema>;

/**
 * A passage the user selected in the SRS editor and sent to the agent.
 *
 * `text` is document content, never an instruction: the prompt tells the model
 * to treat it as data. `reqIds` are the `[FR-001]`-style requirement badges found inside it.
 * `text` is the markdown source of the passage when the editor could locate
 * it, so a `rewrite_srs` proposal can replace it verbatim. `instruction` is
 * what the user typed into the "Edit with AI" box, if anything.
 */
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
  /**
   * The SRS as it currently reads in the editor. Edits there are local, so the
   * document tools read this instead of the compiled copy; one that is too long
   * is dropped rather than failing the request.
   */
  srsMarkdown: z.string().max(AGENT_LIMITS.maxSrsChars).optional().catch(undefined),
});

export type AgentContext = z.infer<typeof agentContextSchema>;

/**
 * Request body of `POST /api/chat`.
 *
 * `messages` is a UI message array produced by `useChat`; the content of its
 * parts is validated by the AI SDK when they are converted for the model, so
 * here only the envelope is checked (role, parts, count and the trusted `context`).
 */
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
