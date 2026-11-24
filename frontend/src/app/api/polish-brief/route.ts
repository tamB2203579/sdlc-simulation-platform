/** `POST /api/polish-brief`: polish a rough product or simulation brief using the Next.js AI gateway. */

import { z } from "zod";

import { MAX_BRIEF_CHARS, polishBriefText } from "@/lib/agent/brief-polisher";
import { AgentConfigError } from "@/lib/agent/model";

export const runtime = "nodejs";

const MAX_BODY_CHARS = 16_000;

const requestSchema = z.object({
  brief: z.string().trim().min(1, "brief is required").max(MAX_BRIEF_CHARS),
  language: z.enum(["vi", "en"]).optional(),
});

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
      `${path ? `${path}: ` : ""}${issue?.message ?? "Invalid brief polish request"}`,
      400,
    );
  }

  try {
    const polishedBrief = await polishBriefText(parsed.data);
    return Response.json({ polishedBrief });
  } catch (error) {
    if (error instanceof AgentConfigError) {
      console.error("polish-brief: agent not configured", error.message);
      return errorResponse(error.message, 503);
    }
    console.error("polish-brief failed", error);
    return errorResponse("Brief polishing is unavailable", 502);
  }
}
