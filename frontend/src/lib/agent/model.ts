/**
 * The language model behind the report agent: the OpenAI-compatible gateway
 * already used by the backend (`LLM_BASE_URL`, e.g. the local LiteLLM proxy).
 * Credentials stay on the server — never expose them through NEXT_PUBLIC_*.
 */

import { createOpenAICompatible } from "@ai-sdk/openai-compatible";

/** Raised when the gateway is not configured; surfaced as a readable UI error. */
export class AgentConfigError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "AgentConfigError";
  }
}

export function agentModel() {
  const apiKey = process.env.LLM_API_KEY;
  const baseURL = process.env.LLM_BASE_URL;
  const modelId = process.env.LLM_MODEL_NAME;

  if (!apiKey || !baseURL || !modelId) {
    throw new AgentConfigError(
      "The agent is not configured: set LLM_API_KEY, LLM_BASE_URL and LLM_MODEL_NAME.",
    );
  }

  const gateway = createOpenAICompatible({ name: "agora-gateway", apiKey, baseURL });
  return gateway(modelId);
}
