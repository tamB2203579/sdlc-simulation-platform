/**
 * `GET /api/chat/threads?simulationId=…`
 *
 * Lists the saved conversations for one simulation, newest first. Only the
 * summary is returned — the message bodies stay in MongoDB until a thread is
 * opened.
 */

import { listChatThreads } from "@/lib/agent/chat-store";
import { SIMULATION_ID_PATTERN } from "@/lib/agent/config";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

export async function GET(request: Request): Promise<Response> {
  const simulationId = new URL(request.url).searchParams.get("simulationId") ?? "";

  if (!SIMULATION_ID_PATTERN.test(simulationId)) {
    return Response.json({ error: "Invalid simulation id" }, { status: 400 });
  }

  try {
    const threads = await listChatThreads(simulationId);
    return Response.json({ threads });
  } catch (error) {
    console.error("chat history list failed", error);
    return Response.json(
      { error: "Chat history is unavailable" },
      { status: 503 },
    );
  }
}
