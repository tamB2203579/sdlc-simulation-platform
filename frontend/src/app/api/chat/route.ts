/** `POST /api/chat`: streams the report agent's answer with read-only tools bound to the request context. */

import { localizedErrorResponse } from "@/lib/api-error";

import { convertToModelMessages, stepCountIs, streamText, type UIMessage } from "ai";

import { appendAssistantTurn, renameChatThread, saveUserTurn } from "@/lib/agent/chat-store";
import { AGENT_LIMITS } from "@/lib/agent/config";
import { chatRequestSchema } from "@/lib/agent/context";
import { AgentConfigError, agentModel } from "@/lib/agent/model";
import { reportAgentPrompt } from "@/lib/agent/prompts/report-agent";
import { suggestThreadTitle } from "@/lib/agent/suggestions";
import { buildTools } from "@/lib/agent/tools";

export const runtime = "nodejs";
// generate_diagram waits up to 90 s for the backend job, plus the answer itself.
export const maxDuration = 180;

/** Browser-facing stream error; provider errors may name the model or endpoint, so they stay in the server log. */
function streamErrorMessage(error: unknown): string {
  console.error("agent stream failed", error);
  return JSON.stringify({ code: error instanceof AgentConfigError ? "service_unavailable" : "request_failed" });
}

export async function POST(request: Request): Promise<Response> {
  const errorResponse = (key: string, status: number) => localizedErrorResponse(request, key, status);
  const raw = await request.text();

  if (raw.length > AGENT_LIMITS.maxBodyChars) {
    return errorResponse("serverMessages.requestTooLarge", 413);
  }

  let body: unknown;
  try {
    body = JSON.parse(raw);
  } catch {
    return errorResponse("serverMessages.invalidJson", 400);
  }

  const parsed = chatRequestSchema.safeParse(body);
  if (!parsed.success) {
    const field = parsed.error.issues[0]?.path.join(".") || "request";
    return localizedErrorResponse(request, "serverMessages.invalidField", 400, { field });
  }

  const { messages, context, threadId } = parsed.data;
  const isFirstTurn = messages.length === 1;

  // Snapshot the turn before streaming (idempotent); a MongoDB failure is logged and never breaks chat.
  const persistTurn: Promise<void> =
    threadId !== undefined
      ? saveUserTurn(threadId, context.simulationId, messages as UIMessage[]).catch(
          (error) => {
            console.error("chat history save failed", error);
          },
        )
      : Promise.resolve();

  try {
    const result = streamText({
      model: agentModel(),
      system: reportAgentPrompt(context.lang, context.selection),
      messages: await convertToModelMessages(messages as UIMessage[]),
      tools: buildTools(context),
      stopWhen: stepCountIs(AGENT_LIMITS.maxSteps),
      temperature: 0.4,
      abortSignal: request.signal,
    });

    return result.toUIMessageStreamResponse({
      onError: streamErrorMessage,
      onFinish: async ({ responseMessage }) => {
        if (threadId === undefined) return;
        await persistTurn;
        try {
          await appendAssistantTurn(threadId, context.simulationId, responseMessage);
        } catch (error) {
          console.error("chat history append failed", error);
        }

        // Name the thread once after the first answer; the derived title stays when generation returns nothing.
        if (!isFirstTurn) return;
        try {
          const title = await suggestThreadTitle([
            ...(messages as UIMessage[]),
            responseMessage,
          ]);
          if (title) await renameChatThread(threadId, context.simulationId, title);
        } catch (error) {
          console.error("chat title save failed", error);
        }
      },
    });
  } catch (error) {
    console.error("Report chat could not start", error);
    if (error instanceof AgentConfigError) {
      return errorResponse("serverMessages.agentConfig", 503);
    }
    const message = error instanceof Error ? error.message : "serverMessages.agentStart";
    return errorResponse(message, 500);
  }
}
