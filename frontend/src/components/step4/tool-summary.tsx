"use client";

/**
 * Readable summary of what a tool call returned, shown when its chip is opened.
 *
 * Each tool gets a few labelled blocks (tags or short lines) built from its
 * compacted output, instead of the raw payload. A tool with nothing worth
 * showing yields no blocks, and its chip stays a plain label.
 */

import { useT } from "@/lib/i18n";

const MAX_TAGS = 8;
const MAX_LINES = 5;
const EXCERPT_CHARS = 280;

type Translate = ReturnType<typeof useT>["t"];
type Row = Record<string, unknown>;

interface Line {
  text: string;
  meta?: string;
}

export type SummaryBlock =
  | { kind: "tags"; title: string; items: string[] }
  | { kind: "lines"; title: string; items: Line[] }
  | { kind: "note"; title?: string; text: string };

export function asRecord(value: unknown): Row | null {
  return value && typeof value === "object" ? (value as Row) : null;
}

export function stringField(value: unknown, key: string): string {
  const field = asRecord(value)?.[key];
  return typeof field === "string" ? field : "";
}

export function numberField(value: unknown, key: string): number | null {
  const field = asRecord(value)?.[key];
  return typeof field === "number" ? field : null;
}

export function arrayLength(value: unknown, key: string): number | null {
  const field = asRecord(value)?.[key];
  return Array.isArray(field) ? field.length : null;
}

function records(value: unknown, key: string): Row[] {
  const field = asRecord(value)?.[key];
  return Array.isArray(field) ? field.map(asRecord).filter((row): row is Row => row !== null) : [];
}

function strings(value: unknown, key: string): string[] {
  const field = asRecord(value)?.[key];
  return Array.isArray(field)
    ? field.filter((item): item is string => typeof item === "string" && item.trim() !== "")
    : [];
}

function arrow(from: string, to: string): string | undefined {
  return from && to ? `${from} → ${to}` : undefined;
}

function joinMeta(...parts: (string | number | null | undefined)[]): string | undefined {
  const kept = parts.filter((part) => part !== null && part !== undefined && part !== "");
  return kept.length ? kept.join(" · ") : undefined;
}

function day(value: string): string {
  return value.slice(0, 10);
}

/** Drops empty blocks so a tool with nothing to show renders no panel. */
function compact(blocks: SummaryBlock[]): SummaryBlock[] {
  return blocks.filter((block) => (block.kind === "note" ? block.text !== "" : block.items.length > 0));
}

function graphBlocks(name: string, output: unknown, t: Translate): SummaryBlock[] {
  const facts = (key: string): Line[] =>
    records(output, key).map((row) => ({
      text: stringField(row, "fact"),
      meta: arrow(stringField(row, "from"), stringField(row, "to")),
    }));

  if (name === "quick_search") {
    return [
      { kind: "tags", title: t("agent.tool.summary.entities"), items: records(output, "entities").map((row) => stringField(row, "name")).filter(Boolean) },
      { kind: "lines", title: t("agent.tool.summary.relations"), items: facts("edges") },
    ];
  }

  if (name === "insight_forge") {
    return [
      { kind: "tags", title: t("agent.tool.summary.subQueries"), items: strings(output, "sub_queries") },
      { kind: "tags", title: t("agent.tool.summary.entities"), items: records(output, "entities").map((row) => stringField(row, "name")).filter(Boolean) },
      { kind: "lines", title: t("agent.tool.summary.chains"), items: strings(output, "relationship_chains").map((text) => ({ text })) },
      { kind: "lines", title: t("agent.tool.summary.facts"), items: strings(output, "facts").map((text) => ({ text })) },
    ];
  }

  const counts = asRecord(asRecord(output)?.counts);
  const types = countTags(asRecord(output)?.entity_types);
  return [
    {
      kind: "note",
      text: counts
        ? t("agent.tool.summary.graphSize", {
            nodes: numberField(counts, "nodes") ?? 0,
            edges: numberField(counts, "edges") ?? 0,
          })
        : "",
    },
    { kind: "tags", title: t("agent.tool.summary.entityTypes"), items: types },
    { kind: "lines", title: t("agent.tool.summary.currentFacts"), items: facts("active_facts") },
    {
      kind: "lines",
      title: t("agent.tool.summary.historicalFacts"),
      items: records(output, "historical_facts").map((row) => {
        const since = day(stringField(row, "valid_at"));
        const until = day(stringField(row, "until"));
        return { text: stringField(row, "fact"), meta: since && until ? `${since} → ${until}` : undefined };
      }),
    },
  ];
}

/** "name · count" tags of a count map, largest first. */
function countTags(value: unknown): string[] {
  return Object.entries(asRecord(value) ?? {})
    .filter((entry): entry is [string, number] => typeof entry[1] === "number")
    .sort((a, b) => b[1] - a[1])
    .map(([key, count]) => `${key} · ${count}`);
}

function requirementBlocks(output: unknown, t: Translate): SummaryBlock[] {
  const stats = asRecord(asRecord(output)?.stats);
  return [
    {
      kind: "lines",
      title: t("agent.tool.summary.requirements"),
      items: records(output, "items").map((row) => ({
        text: stringField(row, "statement"),
        meta: joinMeta(stringField(row, "id"), stringField(row, "kind"), stringField(row, "status")),
      })),
    },
    {
      kind: "lines",
      title: t("agent.tool.summary.threads"),
      items: records(output, "threads").map((row) => ({
        text: stringField(row, "title"),
        meta: stringField(row, "thread_id") || undefined,
      })),
    },
    { kind: "tags", title: t("agent.tool.summary.byKind"), items: countTags(stats?.by_kind) },
    { kind: "tags", title: t("agent.tool.summary.byStatus"), items: countTags(stats?.by_status) },
  ];
}

function overviewBlocks(output: unknown, t: Translate): SummaryBlock[] {
  const run = asRecord(asRecord(output)?.run);
  const consensus = numberField(run, "consensus_index");
  return [
    { kind: "note", text: stringField(asRecord(output)?.project, "name") },
    {
      kind: "tags",
      title: t("agent.tool.summary.run"),
      items: run
        ? [
            t("agent.tool.summary.rounds", {
              current: numberField(run, "current_round") ?? 0,
              total: numberField(run, "total_rounds") ?? 0,
            }),
            t("agent.tool.summary.requirementCount", { count: numberField(run, "requirements") ?? 0 }),
            ...(consensus !== null
              ? [t("agent.tool.summary.consensus", { value: consensus.toFixed(2) })]
              : []),
          ]
        : [],
    },
    {
      kind: "tags",
      title: t("agent.tool.summary.participants"),
      items: records(output, "participants").map((row) =>
        stringField(row, "role") ? `${stringField(row, "name")} (${stringField(row, "role")})` : stringField(row, "name"),
      ),
    },
    { kind: "tags", title: t("agent.tool.summary.unavailable"), items: strings(output, "unavailable") },
  ];
}

function srsBlocks(output: unknown, t: Translate): SummaryBlock[] {
  const markdown = stringField(output, "markdown").trim();
  if (markdown) {
    return [
      {
        kind: "note",
        title: t("agent.tool.summary.excerpt"),
        text: markdown.length > EXCERPT_CHARS ? `${markdown.slice(0, EXCERPT_CHARS - 1)}…` : markdown,
      },
    ];
  }
  return [
    {
      kind: "lines",
      title: t("agent.tool.summary.outline"),
      items: records(output, "outline")
        .filter((row) => (numberField(row, "level") ?? 1) <= 2)
        .map((row) => ({ text: stringField(row, "title") })),
    },
  ];
}

/** The summary blocks for one tool's output; empty when there is nothing to show. */
export function toolSummary(name: string, output: unknown, t: Translate): SummaryBlock[] {
  switch (name) {
    case "quick_search":
    case "insight_forge":
    case "panorama_search":
      return compact(graphBlocks(name, output, t));
    case "lookup_meeting_transcript":
      return compact([
        {
          kind: "lines",
          title: t("agent.tool.summary.statements"),
          items: records(output, "utterances").map((row) => ({
            text: stringField(row, "content"),
            meta: joinMeta(
              stringField(row, "speaker"),
              stringField(row, "role"),
              numberField(row, "rowid") !== null ? `R:${numberField(row, "rowid")}` : undefined,
            ),
          })),
        },
      ]);
    case "lookup_requirements":
      return compact(requirementBlocks(output, t));
    case "get_simulation_overview":
      return compact(overviewBlocks(output, t));
    case "read_srs":
      return compact(srsBlocks(output, t));
    case "generate_diagram":
      return compact([
        { kind: "tags", title: t("agent.tool.summary.linkedReqs"), items: strings(output, "linked_req_ids") },
      ]);
    default:
      return [];
  }
}

function More({ count }: { count: number }) {
  const { t } = useT();
  if (count <= 0) return null;
  return (
    <span className="text-[11px] text-muted-foreground">
      {t("agent.tool.summary.more", { count })}
    </span>
  );
}

function BlockTitle({ title }: { title?: string }) {
  if (!title) return null;
  return (
    <p className="text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">{title}</p>
  );
}

export function ToolSummary({ blocks }: { blocks: SummaryBlock[] }) {
  return (
    <div className="space-y-2.5">
      {blocks.map((block, index) => {
        if (block.kind === "note") {
          return (
            <div key={index} className="space-y-1">
              <BlockTitle title={block.title} />
              <p className="whitespace-pre-wrap break-words text-foreground/90">{block.text}</p>
            </div>
          );
        }

        if (block.kind === "tags") {
          const shown = block.items.slice(0, MAX_TAGS);
          return (
            <div key={index} className="space-y-1">
              <BlockTitle title={block.title} />
              <div className="flex flex-wrap items-center gap-1">
                {shown.map((item, itemIndex) => (
                  <span
                    key={itemIndex}
                    className="max-w-full truncate rounded-md border border-border/70 bg-muted/50 px-1.5 py-0.5 text-[11px] text-foreground/90"
                  >
                    {item}
                  </span>
                ))}
                <More count={block.items.length - shown.length} />
              </div>
            </div>
          );
        }

        const shown = block.items.slice(0, MAX_LINES);
        return (
          <div key={index} className="space-y-1">
            <BlockTitle title={block.title} />
            <ul className="space-y-1">
              {shown.map((item, itemIndex) => (
                <li key={itemIndex} className="border-l-2 border-border pl-2">
                  <p className="line-clamp-2 break-words text-foreground/90">{item.text}</p>
                  {item.meta ? (
                    <p className="truncate text-[10px] text-muted-foreground">{item.meta}</p>
                  ) : null}
                </li>
              ))}
            </ul>
            <More count={block.items.length - shown.length} />
          </div>
        );
      })}
    </div>
  );
}
