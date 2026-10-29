/**
 * `/api/chat/threads/[threadId]?simulationId=…`
 *
 *   GET    one conversation with its full UI message history
 *   PATCH  rename a conversation
 *   DELETE remove a conversation
 *
 * Every operation is scoped to the simulation, so a thread id alone cannot
 * reveal or modify another simulation's conversation.
 */

import {
  deleteChatThread,
  getChatThread,
  renameChatThread,
} from "@/lib/agent/chat-store";
import {
  CHAT_THREAD_ID_PATTERN,
  CHAT_TITLE_MAX_LENGTH,
} from "@/lib/agent/chat-types";
import { SIMULATION_ID_PATTERN } from "@/lib/agent/config";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

/** A rename body is a single short string; anything bigger is not a rename. */
const MAX_TITLE_BODY_CHARS = 2_000;

type ThreadIds =
  | { ok: true; threadId: string; simulationId: string }
  | { ok: false; response: Response };

function readIds(threadId: string, request: Request): ThreadIds {
  const simulationId = new URL(request.url).searchParams.get("simulationId") ?? "";

  if (!CHAT_THREAD_ID_PATTERN.test(threadId)) {
    return {
      ok: false,
      response: Response.json({ error: "Invalid chat id" }, { status: 400 }),
    };
  }
  if (!SIMULATION_ID_PATTERN.test(simulationId)) {
    return {
      ok: false,
      response: Response.json({ error: "Invalid simulation id" }, { status: 400 }),
    };
  }
  return { ok: true, threadId, simulationId };
}

function unavailable(action: string, error: unknown): Response {
  console.error(`chat ${action} failed`, error);
  return Response.json({ error: "Chat history is unavailable" }, { status: 503 });
}

export async function GET(
  request: Request,
  { params }: { params: Promise<{ threadId: string }> },
): Promise<Response> {
  const { threadId: rawThreadId } = await params;
  const ids = readIds(rawThreadId, request);
  if (!ids.ok) return ids.response;

  try {
    const thread = await getChatThread(ids.threadId, ids.simulationId);
    if (!thread) {
      return Response.json({ error: "Chat not found" }, { status: 404 });
    }
    return Response.json({ thread });
  } catch (error) {
    return unavailable("history read", error);
  }
}

export async function PATCH(
  request: Request,
  { params }: { params: Promise<{ threadId: string }> },
): Promise<Response> {
  const { threadId: rawThreadId } = await params;
  const ids = readIds(rawThreadId, request);
  if (!ids.ok) return ids.response;

  const raw = await request.text();
  if (raw.length > MAX_TITLE_BODY_CHARS) {
    return Response.json({ error: "The request is too large" }, { status: 413 });
  }

  let body: unknown;
  try {
    body = JSON.parse(raw);
  } catch {
    return Response.json({ error: "The request body is not valid JSON" }, { status: 400 });
  }

  const rawTitle =
    body && typeof body === "object" && "title" in body
      ? (body as { title?: unknown }).title
      : undefined;
  if (typeof rawTitle !== "string") {
    return Response.json({ error: "title is required" }, { status: 400 });
  }

  // Collapse whitespace so a title can never be blank-looking or wrap oddly.
  const title = rawTitle.replace(/\s+/g, " ").trim();
  if (!title) {
    return Response.json({ error: "The title cannot be empty" }, { status: 400 });
  }
  if (title.length > CHAT_TITLE_MAX_LENGTH) {
    return Response.json(
      { error: `The title cannot exceed ${CHAT_TITLE_MAX_LENGTH} characters` },
      { status: 400 },
    );
  }

  try {
    const thread = await renameChatThread(ids.threadId, ids.simulationId, title);
    if (!thread) {
      return Response.json({ error: "Chat not found" }, { status: 404 });
    }
    return Response.json({ thread });
  } catch (error) {
    return unavailable("rename", error);
  }
}

export async function DELETE(
  request: Request,
  { params }: { params: Promise<{ threadId: string }> },
): Promise<Response> {
  const { threadId: rawThreadId } = await params;
  const ids = readIds(rawThreadId, request);
  if (!ids.ok) return ids.response;

  try {
    const deleted = await deleteChatThread(ids.threadId, ids.simulationId);
    if (!deleted) {
      return Response.json({ error: "Chat not found" }, { status: 404 });
    }
    return new Response(null, { status: 204 });
  } catch (error) {
    return unavailable("delete", error);
  }
}
