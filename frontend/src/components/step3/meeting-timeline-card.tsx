"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  ArrowDownIcon,
  ArrowLeftIcon,
  ArrowRightIcon,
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

/** One number in the run strip: mono micro-label above, tabular value below. */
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
      <span className="font-mono text-[9px] font-medium tracking-[0.18em] text-muted-foreground uppercase">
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
  onBack?: () => void;
  onNextStep?: () => void;
  onStop?: () => void;
  onRerun?: () => void;
  isActionLoading?: boolean;
}

/**
 * Meeting transcript console. A slim run strip (round + counts) on top, then a
 * single vertical axis: every utterance is one row of [time] [axis] [card],
 * ordered oldest-to-newest, with sticky round dividers.
 */

export function MeetingTimelineCard({
  initialUtterances = [],
  initialStats = EMPTY_MEETING_STATS,
  onBack,
  onNextStep,
  onStop,
  onRerun,
  isActionLoading = false,
}: MeetingTimelineCardProps) {
  const { t } = useT();
  const stats = initialStats;
  const utterances = initialUtterances;
  // Sort chronologically first, then group by round, so the axis always reads
  // top-to-bottom in time order even when a caller passes an unsorted list.
  const orderedUtterances = [...utterances].sort(
    (a, b) =>
      a.round_num - b.round_num ||
      a.timestamp.localeCompare(b.timestamp) ||
      a.turn_num - b.turn_num,
  );
  const roundGroups = orderedUtterances.reduce<
    { key: string; round: number; phase: MeetingUtterance["phase"]; items: MeetingUtterance[] }[]
  >((groups, utterance) => {
    // Each speaking turn of a round gets its own section; closing turns share the last round number.
    const key = `${utterance.round_num}-${utterance.phase}`;
    const group = groups.find((item) => item.key === key);
    if (group) group.items.push(utterance);
    else groups.push({ key, round: utterance.round_num, phase: utterance.phase, items: [utterance] });
    return groups;
  }, []);
  const progress =
    stats.total_rounds > 0
      ? Math.min(100, (stats.current_round / stats.total_rounds) * 100)
      : 0;

  // Follow the conversation: keep the newest utterance in view while the reader
  // is at the bottom, and offer a jump back when they scrolled up to read.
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
      <header className="sticky top-16 z-30 shrink-0 rounded-t-xl border-b border-border/60 bg-card/95 backdrop-blur-md shadow-xs lg:top-0">
        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-3 px-4 py-3 sm:px-5">
          <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
            <Stat
              label={t("step3.timeline.roundStat")}
              value={stats.current_round}
              suffix={`/${stats.total_rounds}`}
            />
            {METRICS.map(({ key, value }) => (
              <Stat key={key} label={t(key)} value={value(stats, utterances)} />
            ))}
            <Stat
              label={t("step3.stats.consensus")}
              value={Math.round((stats.consensus_index ?? 0) * 100)}
              suffix="%"
            />
            {!stats.is_running && stats.end_reason ? (
              <span className="rounded-md border border-primary/30 bg-primary/5 px-2 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-wide text-primary">
                {t(`step3.endReason.${stats.end_reason}`)}
              </span>
            ) : null}
          </div>
          <div className="flex flex-wrap items-center gap-2.5">
            {/* Interactive Control Buttons; the run status lives in the phase badge. */}
            {stats.is_running && onStop && (
              <Button
                variant="outline"
                size="sm"
                onClick={onStop}
                disabled={isActionLoading}
                className="h-8 gap-1 rounded-lg px-2.5 font-mono text-[11px] font-medium text-destructive transition-colors hover:border-destructive/40 hover:bg-destructive/10"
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
                className="h-8 gap-1 rounded-lg px-2.5 font-mono text-[11px] font-medium"
              >
                <RotateCcwIcon className="size-3" aria-hidden />
                <span>{t("step3.controls.rerun")}</span>
              </Button>
            )}
            {onBack && (
              <Button
                variant="outline"
                size="sm"
                onClick={onBack}
                disabled={isActionLoading}
                className="h-8 gap-1 rounded-lg px-2.5 font-mono text-[11px] font-medium"
              >
                <ArrowLeftIcon className="size-3" aria-hidden />
                <span>{t("step3.controls.back")}</span>
              </Button>
            )}
            {onNextStep && (
              <Button
                onClick={onNextStep}
                disabled={isActionLoading || stats.is_running}
                className="gap-1.5 rounded-lg bg-gradient-brand px-3 text-[11px] font-semibold text-primary-foreground shadow-xs transition-opacity hover:opacity-90"
              >
                {t("step3.controls.synthesizeSrs")}
                <ArrowRightIcon className="size-3.5" aria-hidden />
              </Button>
            )}
          </div>
        </div>
        {/* Hairline progress: the only full-bleed rule in the console. */}
        <div
          className="h-0.5 w-full bg-border/60"
          role="progressbar"
          aria-valuemin={0}
          aria-valuemax={stats.total_rounds}
          aria-valuenow={stats.current_round}
          aria-label={t("step3.timeline.progressLabel")}
        >
          <div
            className="h-full bg-gradient-brand motion-safe:transition-[width] motion-safe:duration-500"
            style={{ width: `${progress}%` }}
          />
        </div>
        {stats.metrics_history && stats.metrics_history.length > 1 ? (
          <details className="border-t border-border/60 px-4 py-2 sm:px-5">
            <summary className="cursor-pointer font-mono text-[10px] uppercase tracking-widest text-muted-foreground">
              {t("step3.convergence.title", { count: stats.metrics_history.length - 1 })}
            </summary>
            <div className="mt-2 max-h-48 overflow-y-auto">
              <table className="w-full text-right font-mono text-[11px] tabular-nums">
                <thead className="text-muted-foreground">
                  <tr>
                    <th className="text-left font-medium">{t("step3.convergence.round")}</th>
                    <th className="font-medium">{t("step3.convergence.newReqs")}</th>
                    <th className="font-medium">{t("step3.convergence.spec")}</th>
                    <th className="font-medium">{t("step3.convergence.confirmed")}</th>
                    <th className="font-medium">{t("step3.convergence.agenda")}</th>
                  </tr>
                </thead>
                <tbody>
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
                  Đang khởi chạy phiên họp OASIS...
                </p>
                <p className="max-w-sm text-[13px] text-muted-foreground">
                  Các agent (Khách hàng, BA, Chuyên gia kỹ thuật) đang tham gia thảo luận. Lời thoại theo thời gian thực sẽ hiển thị ngay khi vòng 1 bắt đầu.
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
            {roundGroups.map(({ key, round, phase, items }, roundIndex) => (
              <section
                key={`round-${key}`}
                aria-labelledby={`round-${key}`}
                className="pb-4 last:pb-0"
              >
                <h2
                  id={`round-${key}`}
                  className="-mx-4 flex items-center gap-2.5 bg-card/95 px-4 py-2 backdrop-blur-sm sm:-mx-5 sm:px-5"
                >
                  <span className="font-mono text-[9.5px] font-semibold tracking-[0.18em] text-primary uppercase">
                    {t("step3.timeline.round", { n: round })}
                  </span>
                  <span className="font-mono text-[9.5px] tracking-[0.14em] text-muted-foreground uppercase">
                    {t(PHASE_KEY[phase])}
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
                  {stats.is_running && roundIndex === roundGroups.length - 1 && (
                    <TimelineNowMarker round={stats.current_round} speaker={stats.current_speaker} rawPhase={stats.raw_phase} isStarting={stats.is_starting} />
                  )}
                </ol>
              </section>
            ))}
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
