"use client";

import {
  AlertTriangleIcon,
  CheckCircle2Icon,
  FileTextIcon,
  HashIcon,
  HelpCircleIcon,
  PlusCircleIcon,
  QuoteIcon,
  ShieldAlertIcon,
  ShieldCheckIcon,
  type LucideIcon,
} from "lucide-react";

import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import {
  ACTION_CONFIG,
  ACTION_LABEL_KEY,
  roleStyle,
  type MeetingUtterance,
  type SrsActionType,
} from "./types";

const ACTION_ICONS: Record<SrsActionType, LucideIcon> = {
  propose_requirement: PlusCircleIcon,
  clarify_question: HelpCircleIcon,
  elaborate_detail: FileTextIcon,
  assert_constraint: ShieldAlertIcon,
  challenge_assumption: AlertTriangleIcon,
  synthesize_spec: CheckCircle2Icon,
  confirm_spec: ShieldCheckIcon,
};

/**
 * Shared grid of one timeline row: [time] [axis] [card]. Kept in one constant
 * so the utterance rows and the trailing "now" marker line up on the same axis.
 */
export const TIMELINE_ROW =
  "grid grid-cols-[3.5rem_1.5rem_minmax(0,1fr)] gap-x-2 sm:grid-cols-[4rem_1.5rem_minmax(0,1fr)] sm:gap-x-3";

/**
 * One utterance on the single meeting axis. The time sits in the left gutter,
 * a hairline tick connects the axis to the card, and the card itself is split
 * into header (speaker + action), body (statement + evidence) and a mono
 * footer that anchors the event to its round and turn.
 */
export function TimelineUtteranceCard({
  utterance,
  isLast = false,
}: {
  utterance: MeetingUtterance;
  /** Last row on the axis: stop the line at its marker instead of running on. */
  isLast?: boolean;
}) {
  const { t } = useT();

  const action = ACTION_CONFIG[utterance.action] ?? ACTION_CONFIG.elaborate_detail;
  const role = roleStyle(utterance.agent_role, utterance.agent_id);
  const ActionIcon = ACTION_ICONS[utterance.action] ?? FileTextIcon;
  const actionLabel = t(
    ACTION_LABEL_KEY[utterance.action] ?? "step3.actions.elaborateDetail",
  );
  const initial = utterance.agent_name.trim().charAt(0).toUpperCase() || "?";
  const spokenAt = new Date(utterance.timestamp);
  const clock = Number.isNaN(spokenAt.getTime())
    ? utterance.timestamp
    : spokenAt.toLocaleTimeString("en-GB", { hour12: false });

  return (
    <li className={cn(TIMELINE_ROW, "group relative pb-3 first:pt-1 last:pb-0")}>
      {/* Time, right-aligned in the gutter and level with the axis marker. */}
      <time
        dateTime={utterance.timestamp}
        className="pt-3 text-right font-mono text-[10.5px] leading-4 tabular-nums text-muted-foreground"
      >
        {clock}
      </time>

      {/* Axis cell: continuous hairline, role-coloured marker, tick to the card. */}
      <div className="relative flex justify-center">
        <span
          aria-hidden
          className={cn(
            "absolute top-0 w-px bg-border",
            isLast ? "h-5" : "h-[calc(100%_+_0.75rem)]",
          )}
        />
        <span
          aria-hidden
          className={cn(
            "relative z-10 mt-[15px] size-2.5 rounded-full ring-4 ring-card",
            role.dot,
          )}
        />
        <span
          aria-hidden
          className="absolute top-5 left-1/2 h-px w-5 bg-border sm:w-6"
        />
      </div>

      <article className="rounded-xl border border-border bg-card shadow-xs transition-colors duration-150 hover:border-brand-primary/30">
        {/* Header: who spoke, and what kind of act this was. */}
        <header className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1.5 border-b border-border/60 px-3.5 py-2.5 sm:px-4">
          <div className="flex min-w-0 items-center gap-2.5">
            <span
              className={cn(
                "flex size-7 shrink-0 items-center justify-center rounded-full font-mono text-[10.5px] font-semibold ring-1",
                role.avatar,
              )}
              aria-hidden
            >
              {initial}
            </span>
            <div className="min-w-0">
              <h3 className="truncate font-heading text-[13.5px] leading-tight font-semibold text-foreground">
                {utterance.agent_name}
              </h3>
              <p
                className={cn(
                  "mt-0.5 truncate font-mono text-[9.5px] font-medium tracking-[0.14em] uppercase",
                  role.text,
                )}
              >
                {utterance.agent_role}
              </p>
            </div>
          </div>

          <span
            className={cn(
              "inline-flex shrink-0 items-center gap-1 rounded-md border px-1.5 py-0.5 font-mono text-[9.5px] font-semibold tracking-[0.06em] uppercase",
              action.badgeClass,
            )}
          >
            <ActionIcon className="size-3" aria-hidden />
            {actionLabel}
          </span>
        </header>

        {/* Body: the statement, its target requirement and any cited evidence. */}
        <div className="px-3.5 py-3 sm:px-4">
          {utterance.target_req_label && (
            <p className="mb-2 inline-flex max-w-full items-center gap-1 rounded-md border border-primary/20 bg-primary/5 px-1.5 py-0.5 font-mono text-[9.5px] font-medium text-primary">
              <HashIcon className="size-2.5 shrink-0" aria-hidden />
              <span className="truncate">{utterance.target_req_label}</span>
            </p>
          )}

          <p className="text-[13.5px] leading-[1.65] whitespace-pre-line text-foreground/90">
            {utterance.content}
          </p>

          {utterance.evidence && (
            <figure className="mt-3 rounded-r-md border-l-2 border-brand-secondary/60 bg-muted/40 py-2 pr-2.5 pl-3">
              <figcaption className="flex flex-wrap items-center justify-between gap-x-2 gap-y-1">
                <span className="inline-flex items-center gap-1.5 font-mono text-[9px] font-semibold tracking-[0.14em] text-muted-foreground uppercase">
                  <QuoteIcon className="size-3 text-brand-secondary" aria-hidden />
                  {t("step3.timeline.citedEvidence")}
                </span>
                {utterance.evidence_verified && (
                  <span className="inline-flex items-center gap-1 font-mono text-[9.5px] font-medium text-emerald-700 dark:text-emerald-400">
                    <ShieldCheckIcon className="size-3" aria-hidden />
                    {t("step3.timeline.verifiedInGraph")}
                  </span>
                )}
              </figcaption>
              <blockquote className="mt-1 text-[12.5px] leading-relaxed text-muted-foreground italic">
                &ldquo;{utterance.evidence}&rdquo;
              </blockquote>
            </figure>
          )}
        </div>

        {/* Footer: the event's coordinates, in tabular mono like a log line. */}
        <footer className="flex items-center justify-end px-3.5 pb-2.5 sm:px-4">
          <span className="font-mono text-[9.5px] tabular-nums tracking-[0.08em] text-muted-foreground/70">
            R{utterance.round_num} &bull; T{utterance.turn_num}
          </span>
        </footer>
      </article>
    </li>
  );
}

/** Trailing marker on the axis: the run is still going, time keeps flowing. */
export function TimelineNowMarker({
  round,
  speaker,
  rawPhase,
  isStarting,
}: {
  round: number;
  speaker?: string | null;
  rawPhase?: string | null;
  isStarting?: boolean;
}) {
  const { t } = useT();
  const hint =
    rawPhase === "graph_ingestion"
      ? t("step3.timeline.nowGraphSyncHint")
      : isStarting
        ? t("step3.timeline.nowStartingHint")
        : speaker
          ? t("step3.timeline.nowSpeakerHint", { speaker, n: round })
          : t("step3.timeline.nowHint", { n: round });

  return (
    <li className={cn(TIMELINE_ROW, "relative")} aria-live="polite">
      <span className="pt-3 text-right font-mono text-[9.5px] leading-4 font-semibold tracking-[0.12em] text-emerald-700 uppercase dark:text-emerald-400">
        {t("step3.timeline.now")}
      </span>
      <div className="relative flex justify-center">
        <span aria-hidden className="absolute top-0 h-5 w-px bg-border" />
        <span className="relative z-10 mt-[15px] flex size-2.5 items-center justify-center">
          <span
            aria-hidden
            className="absolute size-3.5 rounded-full bg-brand-tertiary/25 motion-safe:animate-ping"
          />
          <span className="relative size-2 rounded-full bg-brand-tertiary ring-4 ring-card" />
        </span>
      </div>
      <p className="pt-3 font-mono text-[9.5px] font-medium tracking-[0.12em] text-muted-foreground uppercase">
        {hint}
      </p>
    </li>
  );
}
