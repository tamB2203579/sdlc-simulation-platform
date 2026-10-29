/**
 * Shapes shared by the chat-history API routes and the browser.
 *
 * Type-only above the wire: no MongoDB import here, so the chat pane can use
 * these types without pulling the driver into the client bundle.
 */

import type { UIMessage } from "ai";

/** ChatGPT-style conversation key: a lowercase UUID generated per chat. */
export const CHAT_THREAD_ID_PATTERN =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** Longest accepted conversation title, shared by the route and the rename input. */
export const CHAT_TITLE_MAX_LENGTH = 80;

/** One row in the history popover. */
export interface ChatThreadSummary {
  id: string;
  /** First user message, trimmed; empty when the thread has no text yet. */
  title: string;
  /** ISO timestamp of the last turn. */
  updatedAt: string;
  messageCount: number;
}

/** A thread with its full UI message history. */
export interface ChatThreadDetail extends ChatThreadSummary {
  simulationId: string;
  createdAt: string;
  messages: UIMessage[];
}

export interface ChatThreadListResponse {
  threads: ChatThreadSummary[];
}

export interface ChatThreadResponse {
  thread: ChatThreadDetail;
}

/** Body of a rename, which only returns the updated summary. */
export interface ChatThreadSummaryResponse {
  thread: ChatThreadSummary;
}
