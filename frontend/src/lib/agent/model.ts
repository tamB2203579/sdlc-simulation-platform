/** Report agent model via the backend's OpenAI-compatible gateway; never expose credentials through NEXT_PUBLIC_*. */

import { createOpenAICompatible } from "@ai-sdk/openai-compatible";

/** Raised when the gateway is not configured; surfaced as a readable UI error. */
export class AgentConfigError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "AgentConfigError";
  }
}

const TEMPERATURE_UNSUPPORTED_RE =
  /(unsupported|not supported|doesn'?t support|does not support|only\s+temperature|may only be set)/i;

const globalForModel = globalThis as unknown as {
  __agoraTemperatureRejected?: Set<string>;
};

/** `(baseURL, modelId)` pairs whose provider rejected `temperature`; skip it on subsequent calls. */
function temperatureRejected(): Set<string> {
  globalForModel.__agoraTemperatureRejected ??= new Set();
  return globalForModel.__agoraTemperatureRejected;
}

function isTemperatureUnsupportedError(status: number, bodyText: string): boolean {
  return (
    status === 400 &&
    /\btemperature\b/i.test(bodyText) &&
    TEMPERATURE_UNSUPPORTED_RE.test(bodyText)
  );
}

function stripTemperatureFromBody(
  body: string,
): { stripped: string; hadTemperature: boolean } {
  try {
    const parsed: unknown = JSON.parse(body);
    if (
      parsed !== null &&
      typeof parsed === "object" &&
      !Array.isArray(parsed) &&
      "temperature" in parsed &&
      (parsed as Record<string, unknown>).temperature !== undefined
    ) {
      const rest = { ...(parsed as Record<string, unknown>) };
      delete rest.temperature;
      return { stripped: JSON.stringify(rest), hadTemperature: true };
    }
  } catch {
    /* non-JSON body */
  }
  return { stripped: body, hadTemperature: false };
}

function headersWithoutContentLength(
  headers: HeadersInit | undefined,
): HeadersInit | undefined {
  if (!headers) return undefined;
  const next = new Headers(headers);
  next.delete("content-length");
  return next;
}

function createTemperatureSafeFetch(cacheKey: string): typeof fetch {
  return async (input, init) => {
    const rejected = temperatureRejected();
    if (typeof init?.body === "string" && rejected.has(cacheKey)) {
      const { stripped, hadTemperature } = stripTemperatureFromBody(init.body);
      if (hadTemperature) {
        return fetch(input, {
          ...init,
          headers: headersWithoutContentLength(init.headers),
          body: stripped,
        });
      }
    }

    const response = await fetch(input, init);
    if (response.status !== 400 || typeof init?.body !== "string") {
      return response;
    }

    const { stripped, hadTemperature } = stripTemperatureFromBody(init.body);
    if (!hadTemperature) {
      return response;
    }

    const errorText = await response.clone().text();
    if (!isTemperatureUnsupportedError(response.status, errorText)) {
      return response;
    }

    rejected.add(cacheKey);
    return fetch(input, {
      ...init,
      headers: headersWithoutContentLength(init.headers),
      body: stripped,
    });
  };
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

  const cacheKey = `${baseURL}\0${modelId}`;
  const gateway = createOpenAICompatible({
    name: "agora-gateway",
    apiKey,
    baseURL,
    fetch: createTemperatureSafeFetch(cacheKey),
    transformRequestBody: (args) => {
      if (temperatureRejected().has(cacheKey) && "temperature" in args) {
        const next = { ...args };
        delete next.temperature;
        return next;
      }
      return args;
    },
  });
  return gateway(modelId);
}
