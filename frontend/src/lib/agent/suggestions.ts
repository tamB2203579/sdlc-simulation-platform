/**
 * Model-written chat chrome: the starter questions of an empty report chat and
 * the automatic title of a new conversation.
 *
 * A finished run's overview is stable, so suggestions are cached per
 * simulation/context/language for a short while: opening several new chats
 * should not cost several model calls. An empty overview returns no
 * suggestions, leaving the caller to show its static fallback.
 *
 * Titles are generated once, after the first answer, from what the user asked
 * and what the agent replied; an empty result means "keep the derived title".
 */

import { generateText, type UIMessage } from "ai";

import { truncateText } from "./budget";
import type { AgentContext } from "./context";
import { agentModel } from "./model";
import { suggestionPrompt } from "./prompts/suggestions";
import { loadOverview, type OverviewPayload } from "./tools/overview";

const OVERVIEW_PROMPT_CHARS = 6_000;
const CACHE_TTL_MS = 10 * 60_000;
const MAX_CACHE_ENTRIES = 200;
const MAX_QUESTION_CHARS = 120;

interface CachedSuggestions {
  at: number;
  suggestions: string[];
}

const globalForSuggestions = globalThis as unknown as {
  __agoraSuggestionCache?: Map<string, CachedSuggestions>;
};

function cache(): Map<string, CachedSuggestions> {
  globalForSuggestions.__agoraSuggestionCache ??= new Map();
  return globalForSuggestions.__agoraSuggestionCache;
}

/** A run with no brief, topic, participant or project data cannot ground questions. */
function hasOverviewContent(overview: OverviewPayload): boolean {
  return Boolean(
    overview.project.name ||
      overview.project.brief ||
      overview.project.analysis_summary ||
      overview.config.hot_topics.length ||
      overview.config.narrative_direction ||
      overview.config.seed_posts.length ||
      overview.participants.length,
  );
}

/**
 * Keep up to `limit` short, unique lines. Models add numbering, bullets or a
 * preamble even when told not to; anything that is not a short line is dropped.
 */
export function parseSuggestions(text: string, limit = 3): string[] {
  const seen = new Set<string>();
  const suggestions: string[] = [];

  for (const rawLine of text.split(/\r?\n/)) {
    const line = rawLine
      .replace(/^\s*[-*•]\s*/, "")
      .replace(/^\s*\d+[.)]\s*/, "")
      .replace(/^["'“”«»]+|["'“”«»]+$/g, "")
      .replace(/\s+/g, " ")
      .trim();

    if (!line || line.length > MAX_QUESTION_CHARS) continue;

    const key = line.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    suggestions.push(line);
    if (suggestions.length === limit) break;
  }

  return suggestions;
}

export async function generateSuggestions(
  context: AgentContext,
): Promise<string[]> {
  const key = `${context.simulationId}:${context.projectId ?? ""}:${context.lang}`;
  const cached = cache().get(key);
  if (cached && Date.now() - cached.at < CACHE_TTL_MS) {
    return cached.suggestions;
  }

  const overview = await loadOverview(context);
  if (!hasOverviewContent(overview)) return [];

  const { system, prompt } = suggestionPrompt(
    context.lang,
    truncateText(JSON.stringify(overview), OVERVIEW_PROMPT_CHARS),
  );
  // Reasoning models spend a few hundred tokens thinking before the three
  // lines; a tight cap yields an empty answer.
  const { text } = await generateText({
    model: agentModel(),
    system,
    prompt,
    temperature: 0.5,
    maxOutputTokens: 1_200,
  });

  const suggestions = parseSuggestions(text);
  if (suggestions.length) {
    if (cache().size >= MAX_CACHE_ENTRIES) cache().clear();
    cache().set(key, { at: Date.now(), suggestions });
  }
  return suggestions;
}

const TITLE_SOURCE_CHARS = 1_000;
const MAX_TITLE_CHARS = 60;

const TITLE_SYSTEM_PROMPT = `You title chat conversations beside a requirements report.
Write a title for the conversation below.
Rules:
- 3 to 6 words, plain text.
- No quotes, markdown, numbering or trailing punctuation.
- Name the concrete subject (feature, requirement, entity or meeting topic), not the user's intent.
- Use the language of the user's message.
Return only the title.`;

/** Concatenated text parts of a message; tool calls and their results are skipped. */
function messageText(message: UIMessage): string {
  return message.parts
    .map((part) => (part.type === "text" ? part.text : ""))
    .join(" ")
    .replace(/\s+/g, " ")
    .trim();
}

/** A single clean line: models add headings, quotes, labels or trailing dots. */
function cleanTitle(text: string): string {
  const line =
    text
      .split(/\r?\n/)
      .map((candidate) => candidate.replace(/^#+\s*/, "").trim())
      .find(Boolean) ?? "";
  const cleaned = line
    .replace(/^(title|tiêu đề)\s*[:–-]\s*/i, "")
    .replace(/^["'“”«»`*_]+|["'“”«»`*_]+$/g, "")
    .replace(/[.!?。]+$/, "")
    .replace(/\s+/g, " ")
    .trim();
  return truncateText(cleaned, MAX_TITLE_CHARS);
}

/**
 * A short title in the user's language, or `""` when generation is impossible.
 *
 * Never throws: the caller keeps the title derived from the first message.
 */
export async function suggestThreadTitle(messages: readonly UIMessage[]): Promise<string> {
  const user = messages.find((message) => message.role === "user" && messageText(message));
  if (!user) return "";
  const assistant = messages.find(
    (message) => message.role === "assistant" && messageText(message),
  );

  const prompt = [
    `<user>\n${truncateText(messageText(user), TITLE_SOURCE_CHARS)}\n</user>`,
    assistant
      ? `<assistant>\n${truncateText(messageText(assistant), TITLE_SOURCE_CHARS)}\n</assistant>`
      : "",
  ]
    .filter(Boolean)
    .join("\n\n");

  try {
    const { text } = await generateText({
      model: agentModel(),
      system: TITLE_SYSTEM_PROMPT,
      prompt,
      temperature: 0.3,
      // Reasoning models spend a few hundred tokens thinking before the title.
      maxOutputTokens: 1_000,
    });
    return cleanTitle(text);
  } catch (error) {
    console.error("chat title generation failed", error);
    return "";
  }
}
