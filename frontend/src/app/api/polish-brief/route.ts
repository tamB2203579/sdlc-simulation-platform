/** `POST /api/polish-brief`: polish a rough product or simulation brief using the Next.js AI gateway. */

import { localizedErrorResponse } from "@/lib/api-error";

import { z } from "zod";

import { MAX_BRIEF_CHARS, polishBriefText } from "@/lib/agent/brief-polisher";
import { AgentConfigError } from "@/lib/agent/model";

export const runtime = "nodejs";

const MAX_BODY_CHARS = 16_000;

const requestSchema = z.object({
  brief: z.string().trim().min(1, "serverMessages.briefRequired").max(MAX_BRIEF_CHARS),
  language: z.enum(["vi", "en"]).optional(),
});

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
    const polishedBrief = await polishBriefText(parsed.data);
    return Response.json({ polishedBrief });
  } catch (error) {
    if (error instanceof AgentConfigError) {
      console.error("polish-brief: agent not configured", error.message);
      return errorResponse(error.message, 503);
    }
    console.error("polish-brief failed", error);
    return errorResponse("serverMessages.briefUnavailable", 502);
  }
}
