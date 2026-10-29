/**
 * `POST /api/chat/suggestions`
 *
 * Three starter questions for an empty report chat, generated from the same
 * project overview the agent reads. The browser sends only the context; the
 * model, the backend calls and the credentials stay server-side.
 */

import { z } from "zod";

import { agentContextSchema } from "@/lib/agent/context";
import { AgentConfigError } from "@/lib/agent/model";
import { generateSuggestions } from "@/lib/agent/suggestions";

export const runtime = "nodejs";

/** The body is one context object; anything bigger is not a suggestion request. */
const MAX_BODY_CHARS = 4_000;

const requestSchema = z.object({ context: agentContextSchema });

function errorResponse(message: string, status: number): Response {
  return Response.json({ error: message }, { status });
}

export async function POST(request: Request): Promise<Response> {
  const raw = await request.text();
  if (raw.length > MAX_BODY_CHARS) {
    return errorResponse("The request is too large", 413);
  }

  let body: unknown;
  try {
    body = JSON.parse(raw);
  } catch {
    return errorResponse("The request body is not valid JSON", 400);
  }

  const parsed = requestSchema.safeParse(body);
  if (!parsed.success) {
    const issue = parsed.error.issues[0];
    const path = issue?.path.join(".");
    return errorResponse(
      `${path ? `${path}: ` : ""}${issue?.message ?? "Invalid suggestion request"}`,
      400,
    );
  }

  try {
    const suggestions = await generateSuggestions(parsed.data.context);
    return Response.json({ suggestions });
  } catch (error) {
    if (error instanceof AgentConfigError) {
      console.error("chat suggestions: agent not configured", error.message);
      return errorResponse(error.message, 503);
    }
    console.error("chat suggestions failed", error);
    return errorResponse("Suggestions are unavailable", 503);
  }
}
