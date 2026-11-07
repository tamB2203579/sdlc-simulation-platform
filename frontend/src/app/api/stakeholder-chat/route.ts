/**
 * `POST /api/stakeholder-chat` — ask one simulated stakeholder why the meeting
 * decided something.
 *
 * Same envelope as `/api/chat` plus the persona (`agentId`) and the requirement
 * in focus. The persona is read from the backend, never from the browser, and
 * the agent only gets the read-only memory tools. Conversations are not saved.
 */

import { convertToModelMessages, stepCountIs, streamText, type UIMessage } from "ai";
import { z } from "zod";

import { BackendError, callBackend } from "@/lib/agent/backend";
import { AGENT_LIMITS } from "@/lib/agent/config";
import { chatRequestSchema } from "@/lib/agent/context";
import { AgentConfigError, agentModel } from "@/lib/agent/model";
import { replyLanguage, stakeholderPrompt, type StakeholderPersona } from "@/lib/agent/prompts/stakeholder-agent";
import { quickSearchTool } from "@/lib/agent/tools/knowledge-graph";
import { requirementsTool } from "@/lib/agent/tools/requirements";
import { transcriptTool } from "@/lib/agent/tools/transcript";

export const runtime = "nodejs";
export const maxDuration = 120;

const requestSchema = chatRequestSchema.extend({
  agentId: z.number().int().min(0).max(500),
  focus: z
    .object({
      reqId: z.string().max(64),
      statement: z.string().max(4000).optional(),
      threadId: z.string().max(64).optional(),
    })
    .optional(),
});

function errorResponse(message: string, status: number): Response {
  return Response.json({ error: message }, { status });
}

export async function POST(request: Request): Promise<Response> {
  const raw = await request.text();
  if (raw.length > AGENT_LIMITS.maxBodyChars) return errorResponse("The request is too large", 413);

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
    return errorResponse(`${path ? `${path}: ` : ""}${issue?.message ?? "Invalid request"}`, 400);
  }
  const { messages, context, agentId, focus } = parsed.data;

  let persona: StakeholderPersona | undefined;
  try {
    const profiles = await callBackend<StakeholderPersona[]>(`/api/simulation/${context.simulationId}/profiles`);
    persona = profiles.find((p) => p.agent_id === agentId);
  } catch (error) {
    const status = error instanceof BackendError && error.status === 404 ? 404 : 502;
    return errorResponse(error instanceof Error ? error.message : "Could not load the stakeholder", status);
  }
  if (!persona) return errorResponse(`Stakeholder ${agentId} is not part of this simulation`, 404);

  try {
    // Answer in the language of the reviewer's latest message, not the interface language.
    const last = [...(messages as UIMessage[])].reverse().find((m) => m.role === "user");
    const lastText = (last?.parts ?? []).map((p) => (p.type === "text" ? p.text : "")).join(" ");
    const result = streamText({
      model: agentModel(),
      system: stakeholderPrompt(persona, replyLanguage(lastText, context.lang), focus),
      messages: await convertToModelMessages(messages as UIMessage[]),
      tools: {
        lookup_meeting_transcript: transcriptTool(context),
        quick_search: quickSearchTool(context),
        lookup_requirements: requirementsTool(context),
      },
      stopWhen: stepCountIs(AGENT_LIMITS.maxSteps),
      temperature: 0.5,
      abortSignal: request.signal,
    });
    return result.toUIMessageStreamResponse({
      onError: (error) => {
        if (error instanceof AgentConfigError) return error.message;
        console.error("stakeholder stream failed", error);
        return "The stakeholder agent failed; check the server logs";
      },
    });
  } catch (error) {
    if (error instanceof AgentConfigError) return errorResponse(error.message, 500);
    return errorResponse(error instanceof Error ? error.message : "The agent could not start", 500);
  }
}
