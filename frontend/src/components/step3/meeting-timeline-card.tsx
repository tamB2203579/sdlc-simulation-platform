"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  ArrowDownIcon,
  FileTextIcon,
  Loader2Icon,
  RotateCcwIcon,
  SquareIcon,
} from "lucide-react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { useT } from "@/lib/i18n";
import {
  EMPTY_MEETING_STATS,
  type MeetingPhase,
  type MeetingStats,
  type MeetingUtterance,
} from "./types";

import {
  TimelineNowMarker,
  TimelineUtteranceCard,
} from "./timeline-utterance-card";

// The reader counts as following the conversation within this distance of the bottom.
const NEAR_BOTTOM_PX = 120;

/** The ancestor that actually scrolls the transcript: the right rail on desktop, the page on mobile. */
function scrollerOf(el: HTMLElement | null): HTMLElement {
  for (let node = el; node; node = node.parentElement) {
    const overflow = getComputedStyle(node).overflowY;
    if ((overflow === "auto" || overflow === "scroll") && node.scrollHeight > node.clientHeight + 1) {
      return node;
    }
  }
  return (document.scrollingElement as HTMLElement | null) ?? document.documentElement;
}

const PHASE_KEY: Record<MeetingPhase, string> = {
  customer: "step3.phase.customer",
  ba: "step3.phase.ba",
  domain_expert: "step3.phase.domain_expert",
  closing: "step3.phase.closing",
  closing_review: "step3.phase.closing_review",
  graph_ingestion: "step3.phase.graph_ingestion",
  normalizing: "step3.phase.normalizing",
};

const METRICS: {
  key: string;
  value: (stats: MeetingStats, utterances: MeetingUtterance[]) => number;
}[] = [
  {
    key: "step3.stats.acts",
    value: (_stats, utterances) => utterances.length,
  },
  { key: "step3.stats.reqs", value: (stats) => stats.requirements_count },
  { key: "step3.stats.specs", value: (stats) => stats.specifications_count },
  { key: "step3.stats.speakers", value: (stats) => stats.active_speakers_count },
];

/** One number in the run strip: label above, tabular value below. */
function Stat({
  label,
  value,
  suffix,
}: {
  label: string;
  value: number;
  suffix?: string;
}) {
  return (
    <div className="flex flex-col gap-1">
      <span className="text-[9px] font-medium tracking-[0.18em] text-muted-foreground uppercase">
        {label}
      </span>
      <span className="font-mono text-[15px] leading-none font-semibold tabular-nums text-foreground">
        {value}
        {suffix && (
          <span className="text-[10px] font-normal text-muted-foreground">
            {suffix}
          </span>
        )}
      </span>
    </div>
  );
}

interface MeetingTimelineCardProps {
  simulationId?: string;
  initialUtterances?: MeetingUtterance[];
  initialStats?: MeetingStats;
  onStop?: () => void;
  onRerun?: () => void;
  isActionLoading?: boolean;
}

/** Meeting transcript console: a run strip, then one time-ordered axis with sticky round dividers. */

export function MeetingTimelineCard({
  initialUtterances = [],
  initialStats = EMPTY_MEETING_STATS,
  onStop,
  onRerun,
  isActionLoading = false,
}: MeetingTimelineCardProps) {
  const { t } = useT();
  const stats = initialStats;
  const utterances = initialUtterances;
  // Sort by time before grouping by round, so the axis reads in order even for unsorted input.
  const orderedUtterances = [...utterances].sort(
    (a, b) =>
      a.round_num - b.round_num ||
      a.timestamp.localeCompare(b.timestamp) ||
      a.turn_num - b.turn_num,
  );
  const roundGroups = orderedUtterances.reduce<
    { key: string; round: number; phase: MeetingUtterance["phase"]; items: MeetingUtterance[] }[]
  >((groups, utterance) => {
    const closing = utterance.phase === "closing" || utterance.phase === "closing_review";
    const key = closing ? "closing" : `${utterance.round_num}-${utterance.phase}`;
    const group = groups.at(-1)?.key === key ? groups.at(-1) : undefined;
    if (group) group.items.push(utterance);
    else groups.push({ key, round: utterance.round_num, phase: utterance.phase, items: [utterance] });
    return groups;
  }, []);
  const limit = stats.round_limit || stats.total_rounds;
  const stage = stats.stage ?? (
    stats.raw_phase === "graph_ingestion" || stats.raw_phase === "normalizing" ? stats.raw_phase
      : stats.raw_phase === "closing" || stats.raw_phase === "closing_review" ? "closing"
      : stats.is_starting || stats.current_round === 0 ? "seeding"
      : "discussion"
  );
  const progress = limit > 0 ? Math.min(100, (stats.completed_rounds / limit) * 100) : 0;

  // Keep the newest utterance in view while at the bottom; offer a jump back after scrolling up.
  const feedRef = useRef<HTMLElement>(null);
  const atBottomRef = useRef(true);
  const seenRef = useRef(0);
  const [unseen, setUnseen] = useState(0);

  const scrollToLatest = useCallback((behavior: ScrollBehavior) => {
    const scroller = scrollerOf(feedRef.current);
    scroller.scrollTo({ top: scroller.scrollHeight, behavior });
    setUnseen(0);
  }, []);

  useEffect(() => {
    const onScroll = () => {
      const scroller = scrollerOf(feedRef.current);
      atBottomRef.current =
        scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < NEAR_BOTTOM_PX;
      if (atBottomRef.current) setUnseen(0);
    };
    // Capture catches scrolls of any ancestor, whichever one holds the transcript.
    window.addEventListener("scroll", onScroll, true);
    return () => window.removeEventListener("scroll", onScroll, true);
  }, []);

  const utteranceCount = utterances.length;
  useEffect(() => {
    const added = utteranceCount - seenRef.current;
    const firstLoad = seenRef.current === 0;
    seenRef.current = utteranceCount;
    if (added <= 0) return;
    if (firstLoad) {
      // A live meeting opens at its latest turn; a finished one opens at the start.
      // eslint-disable-next-line react-hooks/set-state-in-effect -- scrolling the feed resets its unseen counter.
      if (stats.is_running) scrollToLatest("auto");
    } else if (atBottomRef.current) {
      scrollToLatest("smooth");
    } else {
      setUnseen((count) => count + added);
    }
  }, [utteranceCount, scrollToLatest, stats.is_running]);
  return (
    <Card className="flex h-full min-h-[640px] flex-col gap-0 overflow-visible bg-card py-0 shadow-sm">
      <header className="sticky top-27 z-30 shrink-0 rounded-t-xl border-b border-border/60 bg-card/95 backdrop-blur-md shadow-xs md:top-16 lg:top-0">
        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-3 px-4 py-3 sm:px-5">
          <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
            <Stat
              label={t("step3.timeline.roundStat")}
              value={stats.completed_rounds}
              suffix={`/${limit}`}
            />
            {METRICS.map(({ key, value }) => (
              <Stat key={key} label={t(key)} value={value(stats, utterances)} />
            ))}
            <Stat
              label={t("step3.stats.consensus")}
              value={Math.round((stats.consensus_index ?? 0) * 100)}
              suffix="%"
            />
            {stats.open_item_count !== undefined && (
              <Stat label={t("step3.stats.openDecisions")} value={stats.open_item_count} />
            )}
          </div>
          <div className="ml-auto flex flex-wrap items-center justify-end gap-2.5">
            {/* Interactive Control Buttons; the run status lives in the phase badge. */}
            {stats.is_running && onStop && (
              <Button
                variant="outline"
                size="sm"
                onClick={onStop}
                disabled={isActionLoading}
                className="h-8 gap-1 rounded-lg px-2.5 text-[11px] font-medium text-destructive transition-colors hover:border-destructive/40 hover:bg-destructive/10"
              >
                <SquareIcon className="size-3 text-destructive" aria-hidden />
                <span>{t("step3.controls.stop")}</span>
              </Button>
            )}
            {onRerun && (
              <Button
                variant="outline"
                size="sm"
                onClick={onRerun}
                disabled={isActionLoading}
                className="h-8 gap-1 rounded-lg px-2.5 text-[11px] font-medium"
              >
                <RotateCcwIcon className="size-3" aria-hidden />
                <span>{t("step3.controls.rerun")}</span>
              </Button>
            )}
            {!stats.is_running && stats.end_reason && stats.end_reason !== "stopped" ? (
              <span className="rounded-md border border-primary/30 bg-primary/5 px-2 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-wide text-primary">
                {t(`step3.endReason.${stats.end_reason}`)}
              </span>
            ) : null}
          </div>
        </div>
        {(stats.is_running || stats.recommended_rounds > 0) && (
          <div className="flex flex-wrap justify-between gap-x-4 gap-y-1 px-4 pb-2 text-xs text-muted-foreground sm:px-5">
            {stats.is_running && (
              <span role="status">{t(`step3.timeline.stage.${stage}`, { n: stats.current_round })}</span>
            )}
            {stats.recommended_rounds > 0 && (
              <span className="ml-auto">{t("step3.timeline.roundBudget", { recommended: stats.recommended_rounds, limit })}</span>
            )}
          </div>
        )}
        {stats.is_running && stage === "discussion" && limit > 0 && (
          <div
            className="h-0.5 w-full bg-border/60"
            role="progressbar"
            aria-valuemin={0}
            aria-valuemax={limit}
            aria-valuenow={stats.completed_rounds}
            aria-label={t("step3.timeline.progressLabel")}
          >
            <div
              className="h-full bg-primary motion-safe:transition-[width] motion-safe:duration-500"
              style={{ width: `${progress}%` }}
            />
          </div>
        )}
        {stats.normalization_error && (
          <p role="alert" className="border-t border-border/60 px-4 py-2 text-xs text-destructive sm:px-5">
            {t("step3.timeline.normalizationFailed")}
          </p>
        )}
        {!!stats.open_work?.length && (
          <details className="border-t border-border/60 px-4 py-2 text-xs sm:px-5">
            <summary className="cursor-pointer font-medium">
              {t("step3.timeline.openWork", { n: stats.open_work.length })}
            </summary>
            <ul className="mt-2 max-h-44 list-disc space-y-1 overflow-y-auto pl-4 text-muted-foreground">
              {stats.open_work.map((item, index) => (
                <li key={index}>
                  {t(`step3.timeline.openWorkReason.${item.reason}`, {
                    id: "post_id" in item ? item.post_id : "",
                    text: "question" in item ? item.question : "topic" in item ? item.topic : "",
                  })}
                </li>
              ))}
            </ul>
          </details>
        )}
        {stats.metrics_history && stats.metrics_history.length > 1 ? (
          <details className="border-t border-border/60 px-4 py-2 sm:px-5">
            <summary className="cursor-pointer text-[10px] uppercase tracking-widest text-muted-foreground">
              {t("step3.convergence.title", { count: stats.metrics_history.length - 1 })}
            </summary>
            <div className="mt-2 max-h-48 overflow-y-auto">
              <table className="w-full text-right text-[11px]">
                <thead className="text-muted-foreground">
                  <tr>
                    <th className="text-left font-medium">{t("step3.convergence.round")}</th>
                    <th className="font-medium">{t("step3.convergence.newReqs")}</th>
                    <th className="font-medium">{t("step3.convergence.spec")}</th>
                    <th className="font-medium">{t("step3.convergence.confirmed")}</th>
                    <th className="font-medium">{t("step3.convergence.agenda")}</th>
                  </tr>
                </thead>
                <tbody className="font-mono tabular-nums">
                  {stats.metrics_history.slice(1).map((row) => (
                    <tr key={row.round} className="border-t border-border/40">
                      <td className="py-0.5 text-left">{row.round}</td>
                      <td>{row.new_requirements > 0 ? `+${row.new_requirements}` : 0}</td>
                      <td>{Math.round(row.spec_rate * 100)}%</td>
                      <td>{Math.round(row.confirm_rate * 100)}%</td>
                      <td>{Math.round(row.agenda_rate * 100)}%</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
        ) : null}
      </header>
      {/* Transcript body: one axis, oldest at the top. */}
      <section
        aria-label={t("step3.timeline.feedLabel")}
        aria-busy={stats.is_running}
        ref={feedRef}
        className="relative flex-1"
      >
        {roundGroups.length === 0 ? (
          <div className="flex flex-col items-center justify-center gap-3 px-6 py-24 text-center">
            {stats.is_running ? (
              <>
                <div className="relative flex size-10 items-center justify-center">
                  <span className="absolute size-10 animate-ping rounded-full bg-brand-primary/20" />
                  <span className="relative flex size-8 items-center justify-center rounded-full border border-primary bg-primary/10 text-primary">
                    <Loader2Icon className="size-4 animate-spin" />
                  </span>
                </div>
                <p className="font-heading text-[14px] font-semibold text-foreground">
                  {t("step3.timeline.startingTitle")}
                </p>
                <p className="max-w-sm text-[13px] text-muted-foreground">
                  {t("step3.timeline.startingHint")}
                </p>
              </>
            ) : (
              <>
                <span className="flex size-9 items-center justify-center rounded-full border border-border text-muted-foreground">
                  <FileTextIcon className="size-4" aria-hidden />
                </span>
                <p className="font-heading text-[13px] font-semibold text-foreground">
                  {t("step3.timeline.emptyTitle")}
                </p>
                <p className="max-w-xs text-[13px] text-muted-foreground">
                  {t("step3.timeline.emptyHint")}
                </p>
              </>
            )}
          </div>
        ) : (
          <div className="px-4 py-4 sm:px-5">
            {roundGroups.map(({ key, round, phase, items }, roundIndex) => {
              const sectionId = `round-${key}-${roundIndex}`;
              return (
                <section
                  key={sectionId}
                  aria-labelledby={sectionId}
                  className="pb-4 last:pb-0"
                >
                  <h2
                    id={sectionId}
                    className="-mx-4 flex items-center gap-2.5 bg-card/95 px-4 py-2 backdrop-blur-sm sm:-mx-5 sm:px-5"
                  >
                    <span className="text-[9.5px] font-semibold tracking-[0.18em] text-primary uppercase">
                      {key === "closing" ? t("step3.timeline.closingStage") : t("step3.timeline.round", { n: round })}
                    </span>
                    <span className="text-[9.5px] tracking-[0.14em] text-muted-foreground uppercase">
                      {key === "closing" ? null : t(PHASE_KEY[phase])}
                    </span>
                    <span className="h-px flex-1 bg-border" aria-hidden />
                  </h2>
                  <ol className="mt-2">
                    {items.map((utterance, index) => (
                      <TimelineUtteranceCard
                        key={utterance.id}
                        utterance={utterance}
                        isLast={
                          !stats.is_running &&
                          roundIndex === roundGroups.length - 1 &&
                          index === items.length - 1
                        }
                      />
                    ))}
                    {/* The run is still going: keep the axis open at "now". */}
                    {stats.is_running && stage === "discussion" && roundIndex === roundGroups.length - 1 && (
                      <TimelineNowMarker round={stats.current_round} speaker={stats.current_speaker} rawPhase={stats.raw_phase} isStarting={stats.is_starting} />
                    )}
                  </ol>
                </section>
              );
            })}
          </div>
        )}
        {unseen > 0 && (
          <div className="pointer-events-none sticky bottom-4 z-30 flex justify-center">
            <button
              type="button"
              onClick={() => scrollToLatest("smooth")}
              className="pointer-events-auto inline-flex cursor-pointer items-center gap-1.5 rounded-full bg-primary px-3.5 py-1.5 text-xs font-medium text-primary-foreground shadow-lg transition-colors hover:bg-primary/90"
            >
              <ArrowDownIcon className="size-3.5" aria-hidden />
              {t("step3.timeline.newMessages", { n: unseen })}
            </button>
          </div>
        )}
      </section>
    </Card>
  );
}
