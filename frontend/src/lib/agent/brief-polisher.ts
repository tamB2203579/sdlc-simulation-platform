/** Polish a user's rough text via the Next.js AI gateway without inventing facts or adding narrative. */

import { generateText } from "ai";

import { agentModel } from "./model";

export const MAX_BRIEF_CHARS = 8_000;

const POLISH_SYSTEM_PROMPT = `Polish the user's draft so the wording, grammar, flow, and clarity read naturally and concisely.
Rules:
- Preserve the user's exact meaning, facts, terms, and scope; do NOT invent new details or add system or simulation framing.
- Write in the same language as the user's draft; only if the draft's language is ambiguous, use the fallback language named in the prompt.
- Output only the polished text as plain prose (no Markdown headings, no wrapping quotes, no preamble, and no bullet symbols unless the draft already uses a list).`;

const LANGUAGE_NAMES = {
  en: "English",
  vi: "Vietnamese (Tiếng Việt)",
} as const;

export interface PolishBriefInput {
  brief: string;
  language?: "vi" | "en";
}

/** Strip accidental wrapping quotes or Markdown code fences around the model output. */
function cleanPolishedText(raw: string): string {
  let text = raw.trim();
  if (text.startsWith("```")) {
    const newline = text.indexOf("\n");
    text = newline === -1 ? text.slice(3) : text.slice(newline + 1);
    if (text.trimEnd().endsWith("```")) {
      text = text.trimEnd().slice(0, -3);
    }
    text = text.trim();
  }
  return text.replace(/^["'“”«»]+|["'“”«»]+$/g, "").trim();
}

export async function polishBriefText({
  brief,
  language,
}: PolishBriefInput): Promise<string> {
  const draft = brief.trim();
  if (!draft) {
    throw new Error("Brief must not be blank");
  }

  const fallback = language && language in LANGUAGE_NAMES ? LANGUAGE_NAMES[language] : LANGUAGE_NAMES.en;
  const prompt = `# Fallback language (only if draft is ambiguous)\n${fallback}\n\n# Draft to polish\n${draft}`;

  // Reasoning models think first; keep maxOutputTokens generous so output is never empty.
  const { text } = await generateText({
    model: agentModel(),
    system: POLISH_SYSTEM_PROMPT,
    prompt,
    temperature: 0.4,
    maxOutputTokens: 2_000,
  });

  const polished = cleanPolishedText(text);
  if (!polished) {
    throw new Error("The language model returned an empty brief");
  }
  return polished;
}
