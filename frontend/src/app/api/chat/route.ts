/**
 * `POST /api/chat` — streaming endpoint for the Step 4 report agent.
 *
 * The browser sends the UI message history plus the simulation context; the
 * route binds the read-only tools to that context, streams the answer back as
 * an AI SDK UI message stream, and keeps the LLM credentials server-side.
 */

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

function errorResponse(message: string, status: number): Response {
  return Response.json({ error: message }, { status });
}

/** A human-readable message for a stream error, whatever shape it arrives in. */
function streamErrorMessage(error: unknown): string {
  if (error instanceof AgentConfigError) return error.message;
  if (typeof error === "string" && error) return error;
  if (error instanceof Error) {
    if (error.message) return error.message;
    const cause = (error as { cause?: unknown }).cause;
    if (cause instanceof Error && cause.message) return cause.message;
  }
  if (error && typeof error === "object" && "message" in error) {
    const message = (error as { message?: unknown }).message;
    if (typeof message === "string" && message) return message;
  }
  return "The agent stream failed";
}

export async function POST(request: Request): Promise<Response> {
  const raw = await request.text();

  if (raw.length > AGENT_LIMITS.maxBodyChars) {
    return errorResponse("The request is too large", 413);
  }

  let body: unknown;
  try {
    body = JSON.parse(raw);
  } catch {
    return errorResponse("The request body is not valid JSON", 400);
  }

  const parsed = chatRequestSchema.safeParse(body);
  if (!parsed.success) {
    const issue = parsed.error.issues[0];
    const path = issue?.path.join(".");
    return errorResponse(
      `${path ? `${path}: ` : ""}${issue?.message ?? "Invalid chat request"}`,
      400,
    );
  }

  const { messages, context, threadId } = parsed.data;
  const isFirstTurn = messages.length === 1;

  // Snapshot the turn before the first token streams. The browser already sent
  // the full history, so replacing the stored copy is idempotent; the reply is
  // appended when the stream finishes. A MongoDB failure must never break chat,
  // so it is logged and the answer still streams.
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

        // Name the thread once, after the first answer, like a chat app would.
        // The derived first-message title stays when generation returns nothing.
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
    if (error instanceof AgentConfigError) {
      return errorResponse(error.message, 500);
    }
    const message = error instanceof Error ? error.message : "The agent could not start";
    return errorResponse(message, 500);
  }
}
