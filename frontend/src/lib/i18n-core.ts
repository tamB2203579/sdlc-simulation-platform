/** Shared catalog access for React views, request errors and persisted system messages. */
import en from "@/locales/en.json";
import vi from "@/locales/vi.json";

export type Lang = "en" | "vi";
export type TranslationVars = Record<string, string | number>;
export type Translate = (key: string, vars?: TranslationVars) => string;
export const LOCALES: Record<Lang, string> = { en: "en-GB", vi: "vi-VN" };

/** Honor supported browser language preferences, including regional tags and quality weights. */
export function requestLanguage(request: Pick<Request, "headers">): Lang {
  const preferences = (request.headers.get("accept-language") ?? "en").split(",").map((item) => {
    const [tag, ...params] = item.trim().split(";");
    const quality = params.find((param) => param.trim().startsWith("q="));
    return { lang: tag.toLowerCase().split("-")[0], q: quality ? Number(quality.trim().slice(2)) : 1 };
  }).filter((item) => item.q > 0).sort((a, b) => b.q - a.q);
  const preferred = preferences.find((item) => item.lang === "en" || item.lang === "vi");
  return preferred?.lang === "vi" ? "vi" : "en";
}

function flatten(value: unknown, prefix = "", out: Record<string, string> = Object.create(null)): Record<string, string> {
  if (typeof value === "string") out[prefix] = value;
  else if (value && typeof value === "object") {
    for (const [key, child] of Object.entries(value)) flatten(child, prefix ? `${prefix}.${key}` : key, out);
  }
  return out;
}

const catalogs = { en: flatten(en), vi: flatten(vi) };

export function translate(lang: Lang, key: string, vars: TranslationVars = {}): string {
  const template = catalogs[lang][key] ?? catalogs.en[key] ?? key;
  // Replace in a single pass so user values containing braces stay verbatim.
  return template.replace(/\{(\w+)\}/g, (token, name: string) => String(vars[name] ?? token));
}

const exact = new Map<string, string>();
const templates: { key: string; pattern: RegExp; names: string[]; specificity: number }[] = [];
for (const catalog of Object.values(catalogs)) {
  for (const [key, template] of Object.entries(catalog)) {
    if (!/\{\w+\}/.test(template)) {
      // Identical English text can belong to several UI labels; all are equivalent here.
      if (!exact.has(template)) exact.set(template, key);
      continue;
    }
    const names: string[] = [];
    const specificity = template.replace(/\{\w+\}/g, "").length;
    if (specificity < 8) continue;
    const escaped = template.split(/(\{\w+\})/g).map((part) => {
      const placeholder = /^\{(\w+)\}$/.exec(part);
      if (placeholder) { names.push(placeholder[1]); return "([\\s\\S]*?)"; }
      return part.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    }).join("");
    templates.push({ key, pattern: new RegExp(`^${escaped}$`), names, specificity });
  }
}
templates.sort((a, b) => b.specificity - a.specificity);

/** Translate known backend/previously saved messages; preserve source data unless a UI fallback is supplied. */
function catalogMessage(raw: string): { key: string; vars?: TranslationVars } | null {
  // Chat transports may surface a JSON error body as Error.message.
  if (raw.startsWith("{") && raw.length <= 4096) {
    try {
      const body: unknown = JSON.parse(raw);
      if (body && typeof body === "object" && "error" in body && typeof body.error === "string") raw = body.error;
    } catch { /* A provider diagnostic may contain braces without being JSON. */ }
  }
  if (catalogs.en[raw] !== undefined) return { key: raw };
  const key = exact.get(raw);
  if (key) return { key };
  if (raw.length <= 4096) {
    for (const template of templates) {
      const match = template.pattern.exec(raw);
      if (!match) continue;
      const vars = Object.fromEntries(template.names.map((name, i) => [name, match[i + 1]]));
      return { key: template.key, vars };
    }
  }
  return null;
}

export function localizeMessage(lang: Lang, raw: string, fallback?: string): string {
  const found = catalogMessage(raw);
  return found ? translate(lang, found.key, found.vars) : (fallback ?? raw);
}

const USER_MESSAGE_KEYS: Record<string, string> = {
  "serverMessages.invalidField": "userErrors.invalidRequest",
  "serverMessages.invalidJson": "userErrors.invalidRequest",
  "serverMessages.invalidChat": "userErrors.invalidRequest",
  "serverMessages.invalidRequest": "userErrors.invalidRequest",
  "serverMessages.agentConfig": "userErrors.serviceUnavailable",
  "serverMessages.agentStream": "userErrors.chatUnavailable",
  "serverMessages.agentStart": "userErrors.chatUnavailable",
  "serverMessages.stakeholderStream": "userErrors.chatUnavailable",
  "serverMessages.stakeholderMissing": "userErrors.stakeholderUnavailable",
  "serverMessages.simulationIdInvalid": "userErrors.sessionUnavailable",
  "serverMessages.simulationInvalid": "userErrors.sessionUnavailable",
  "notifications.requestStatus": "notifications.requestFailed",
  "notifications.drawioTimeout": "userErrors.diagramUnavailable",
  "serverMessages.fileNotFound": "userErrors.fileUnavailable",
  "serverMessages.fileReadFailed": "userErrors.fileUnreadable",
  "serverMessages.pdfOpenFailed": "userErrors.fileUnreadable",
  "serverMessages.pdfReadFailed": "userErrors.fileUnreadable",
  "serverMessages.docxOpenFailed": "userErrors.fileUnreadable",
  "serverMessages.graphBuildFailed": "workspace.log.buildFailed",
  "serverMessages.roundBounds": "userErrors.roundBounds",
  "serverMessages.titleRequired": "userErrors.titleRequired",
  "serverMessages.briefRequired": "userErrors.briefRequired",
};

/** Display only known application messages, without interpolating field names or provider diagnostics. */
export function userMessage(lang: Lang, raw: string, fallback: string): string {
  const found = catalogMessage(raw);
  if (!found) return fallback;
  const replacement = USER_MESSAGE_KEYS[found.key];
  if (replacement) return translate(lang, replacement, found.vars);
  if (Object.keys(found.vars ?? {}).some((name) => ["error", "field", "path", "event", "status"].includes(name))) return fallback;
  return translate(lang, found.key, found.vars);
}

/** Translate fixed classification codes; project-specific labels stay verbatim. */
export function valueLabel(value: string, t: Translate): string {
  const key = `labels.${value.toLowerCase().replace(/[\s-]+/g, "_")}`;
  const label = t(key);
  return label === key ? value : label;
}
