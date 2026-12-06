/** Only these public categories may drive chat messages and recovery actions. */
export const CHAT_FAILURES = {
  request_failed: { messageKey: "userErrors.chatUnavailable", action: "retry" },
  service_unavailable: { messageKey: "userErrors.serviceUnavailable", action: "retry" },
  session_unavailable: { messageKey: "userErrors.sessionUnavailable", action: "home" },
  stakeholder_unavailable: { messageKey: "userErrors.stakeholderUnavailable", action: "reload" },
  invalid_request: { messageKey: "userErrors.invalidRequest", action: "reload" },
  message_too_long: { messageKey: "userErrors.messageTooLong", action: "edit" },
} as const;

export type ChatErrorCode = keyof typeof CHAT_FAILURES;

function isChatErrorCode(code: unknown): code is ChatErrorCode {
  return typeof code === "string" && Object.hasOwn(CHAT_FAILURES, code);
}

/** API and stream transports wrap failures differently; never use their raw text as UI copy. */
export function chatFailure(error: Error): (typeof CHAT_FAILURES)[ChatErrorCode] {
  if (error.message.length <= 16_384) {
    try {
      const payload: unknown = JSON.parse(error.message);
      if (payload && typeof payload === "object" && "code" in payload && isChatErrorCode(payload.code)) {
        return CHAT_FAILURES[payload.code];
      }
    } catch { /* Network and provider failures have no public category. */ }
  }
  return CHAT_FAILURES.request_failed;
}

/** Keep field paths and HTTP status details inside the implementation. */
export function apiErrorCode(key: string, status: number, field?: string | number): ChatErrorCode {
  if (["serverMessages.simulationIdInvalid", "serverMessages.simulationInvalid", "serverMessages.simulationNotFound", "Simulation not found", "Invalid simulation ID"].includes(key)
    || (key === "serverMessages.invalidField" && ["context.simulationId", "context.projectId"].includes(String(field)))) return "session_unavailable";
  if (key === "serverMessages.stakeholderMissing") return "stakeholder_unavailable";
  if (key === "serverMessages.agentConfig" || status === 503) return "service_unavailable";
  if (status === 413) return "message_too_long";
  if (status === 400) return "invalid_request";
  return "request_failed";
}
