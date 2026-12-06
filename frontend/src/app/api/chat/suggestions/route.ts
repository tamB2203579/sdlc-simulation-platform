/** `POST /api/chat/suggestions`: three starter questions for an empty report chat, from the project overview. */

import { localizedErrorResponse } from "@/lib/api-error";

import { z } from "zod";

import { agentContextSchema } from "@/lib/agent/context";
import { AgentConfigError } from "@/lib/agent/model";
import { generateSuggestions } from "@/lib/agent/suggestions";

export const runtime = "nodejs";

/** The body is one context object; anything bigger is not a suggestion request. */
const MAX_BODY_CHARS = 4_000;

const requestSchema = z.object({ context: agentContextSchema });

export async function POST(request: Request): Promise<Response> {
  const errorResponse = (key: string, status: number) => localizedErrorResponse(request, key, status);
  const raw = await request.text();
  if (raw.length > MAX_BODY_CHARS) {
    return errorResponse("serverMessages.requestTooLarge", 413);
  }

  let body: unknown;
  try {
    body = JSON.parse(raw);
  } catch {
    return errorResponse("serverMessages.invalidJson", 400);
  }

  const parsed = requestSchema.safeParse(body);
  if (!parsed.success) {
    const field = parsed.error.issues[0]?.path.join(".") || "request";
    return localizedErrorResponse(request, "serverMessages.invalidField", 400, { field });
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
    return errorResponse("serverMessages.suggestionsUnavailable", 503);
  }
}
