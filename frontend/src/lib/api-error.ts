import { requestLanguage, translate, userMessage, type TranslationVars } from "./i18n-core";
import { apiErrorCode, CHAT_FAILURES } from "./chat-error";

/** Public API failures use the same catalog as the UI; provider diagnostics stay in server logs. */
export function localizedErrorResponse(request: Request, key: string, status: number, vars?: TranslationVars): Response {
  const lang = requestLanguage(request);
  const code = apiErrorCode(key, status, vars?.field);
  const fallback = translate(lang, code === "request_failed" ? "notifications.serverError" : CHAT_FAILURES[code].messageKey);
  // Invalid session metadata gets a recovery message instead of a validation-field path.
  const error = code === "session_unavailable" ? fallback : userMessage(lang, vars ? translate("en", key, vars) : key, fallback);
  return Response.json({ error, code }, { status });
}
