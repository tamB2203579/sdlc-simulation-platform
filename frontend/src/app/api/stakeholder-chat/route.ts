/** `POST /api/stakeholder-chat`: ask one simulated stakeholder (persona read from the backend) with read-only memory tools. */

import { localizedErrorResponse } from "@/lib/api-error";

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

export async function POST(request: Request): Promise<Response> {
  const errorResponse = (key: string, status: number) => localizedErrorResponse(request, key, status);
  const raw = await request.text();
  if (raw.length > AGENT_LIMITS.maxBodyChars) return errorResponse("serverMessages.requestTooLarge", 413);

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
  const { messages, context, agentId, focus } = parsed.data;

  let persona: StakeholderPersona | undefined;
  try {
    const profiles = await callBackend<StakeholderPersona[]>(`/api/simulation/${context.simulationId}/profiles`);
    persona = profiles.find((p) => p.agent_id === agentId);
  } catch (error) {
    console.error("Stakeholder could not be loaded", error);
    const status = error instanceof BackendError && error.status === 404 ? 404 : 502;
    return errorResponse(error instanceof Error ? error.message : "serverMessages.stakeholderLoadFailed", status);
  }
  if (!persona) return localizedErrorResponse(request, "serverMessages.stakeholderMissing", 404, { id: agentId });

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
        console.error("stakeholder stream failed", error);
        return JSON.stringify({ code: error instanceof AgentConfigError ? "service_unavailable" : "request_failed" });
      },
    });
  } catch (error) {
    console.error("Stakeholder chat could not start", error);
    if (error instanceof AgentConfigError) return errorResponse("serverMessages.agentConfig", 503);
    return errorResponse(error instanceof Error ? error.message : "serverMessages.agentStart", 500);
  }
}
