"use client";

/** Review side panel for the selected requirement: evidence, comments and history. */

import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { CheckCircle2, CircleAlert, History, Loader2, MessageSquare, PanelRight, Pin, Quote } from "lucide-react";

import type { ReportRequirement, RequirementReview, ReviewState } from "@/api/report";
import { lookupTranscript, type TranscriptUtterance } from "@/api/simulation";
import type { GraphData } from "@/components/graph";
import { ACTION_CONFIG, ACTION_LABEL_KEY, roleStyle, type SrsActionType } from "@/components/step3/types";
import { KnowledgePane } from "@/components/step4/knowledge-pane";
import { useSrsSync } from "@/components/step4/srs-sync-context";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { postIdOf } from "@/lib/report/review";
import { useT } from "@/lib/i18n";
import { roleLabel } from "@/lib/role-label";
import type { Project } from "@/lib/types";
import { cn } from "@/lib/utils";

type Tab = "evidence" | "comments" | "history";

const TABS: { id: Tab; Icon: typeof Quote }[] = [
  { id: "evidence", Icon: Quote },
  { id: "comments", Icon: MessageSquare },
  { id: "history", Icon: History },
];

interface ReviewSidePanelProps {
  id: string;
  simulationId: string;
  requirement: ReportRequirement | undefined;
  review: RequirementReview | undefined;
  reviews: ReviewState | null;
  graph: GraphData;
  project: Project | null;
  graphLoading: boolean;
  locked: boolean;
  busy: boolean;
  /** Resolves true when the comment was saved. */
  onComment: (text: string) => Promise<boolean>;
  className?: string;
}

function formatTime(value: string | null | undefined, locale: string): string {
  return value ? new Date(value).toLocaleString(locale) : "—";
}

export function ReviewSidePanel({
  id,
  simulationId,
  requirement,
  review,
  reviews,
  graph,
  project,
  graphLoading,
  locked,
  busy,
  onComment,
  className,
}: ReviewSidePanelProps) {
  const { t } = useT();
  const { focusRequest, focusGraph } = useSrsSync();
  const [tab, setTab] = useState<Tab>("evidence");
  const hiddenAtFocusNonce = useRef(focusRequest.nonce);

  function selectTab(next: Tab) {
    if (tab === next) return;
    if (tab === "evidence") hiddenAtFocusNonce.current = focusRequest.nonce;
    if (next === "evidence" && focusRequest.nonce !== hiddenAtFocusNonce.current) {
      focusGraph(focusRequest.nodeIds);
    }
    setTab(next);
  }

  function handleTabKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    const current = TABS.findIndex(({ id }) => id === tab);
    let next: number;
    switch (event.key) {
      case "ArrowLeft": next = (current + TABS.length - 1) % TABS.length; break;
      case "ArrowRight": next = (current + 1) % TABS.length; break;
      case "Home": next = 0; break;
      case "End": next = TABS.length - 1; break;
      default: return;
    }
    event.preventDefault();
    event.currentTarget.querySelectorAll<HTMLButtonElement>("[role=tab]")[next]?.focus();
    selectTab(TABS[next].id);
  }

  return (
    <aside
      id={id}
      aria-labelledby="review-details-heading"
      className={cn(
        "flex min-h-0 flex-col overflow-hidden rounded-xl border border-border/80 bg-card ring-1 ring-foreground/5",
        className,
      )}
    >
      <header className="flex shrink-0 flex-wrap items-center gap-x-2 gap-y-1 px-4 pt-4 pb-2">
        <PanelRight className="size-4 shrink-0 text-primary" aria-hidden />
        <h2 id="review-details-heading" className="font-heading text-base font-bold">{t("step5.panel.aria")}</h2>
        {review ? (
          <span className="rounded-md bg-primary/10 px-1.5 py-0.5 font-mono text-[11px] font-semibold text-primary">{review.req_id}</span>
        ) : null}
        {requirement?.title ? <p className="basis-full truncate text-xs text-muted-foreground" title={requirement.title}>{requirement.title}</p> : null}
      </header>
      <div role="tablist" aria-label={t("step5.panel.aria")} onKeyDown={handleTabKeyDown} className="flex shrink-0 gap-1 border-b border-border/70 px-3">
        {TABS.map(({ id: tabId, Icon }) => (
          <button
            key={tabId}
            id={`${id}-${tabId}-tab`}
            type="button"
            role="tab"
            aria-controls={`${id}-${tabId}-panel`}
            aria-selected={tab === tabId}
            tabIndex={tab === tabId ? 0 : -1}
            onClick={() => selectTab(tabId)}
            className={cn(
              "inline-flex min-w-0 flex-1 cursor-pointer items-center justify-center gap-1.5 border-b-2 px-1.5 py-2 text-xs font-medium transition-colors",
              tab === tabId ? "border-primary text-primary" : "border-transparent text-muted-foreground hover:bg-muted/50",
            )}
          >
            <Icon className="size-3.5 shrink-0 max-[360px]:hidden" aria-hidden />
            {t(`step5.panel.${tabId}`)}
          </button>
        ))}
      </div>

      {/* Keep the graph mounted so changing tabs preserves its layout and viewport. */}
      <div
        id={`${id}-evidence-panel`}
        role="tabpanel"
        aria-labelledby={`${id}-evidence-tab`}
        className={cn("min-h-0 flex-1 flex-col overflow-y-auto p-3", tab === "evidence" ? "flex" : "hidden")}
      >
        <EvidenceTab
          active={tab === "evidence"}
          simulationId={simulationId}
          requirement={requirement}
          review={review}
          graph={graph}
          project={project}
          graphLoading={graphLoading}
        />
      </div>
      <div id={`${id}-comments-panel`} role="tabpanel" aria-labelledby={`${id}-comments-tab`} hidden={tab !== "comments"} className="min-h-0 flex-1 overflow-y-auto p-3">
        <CommentsTab key={`${simulationId}:${review?.req_id}`} review={review} locked={locked} busy={busy} onComment={onComment} />
      </div>
      <div id={`${id}-history-panel`} role="tabpanel" aria-labelledby={`${id}-history-tab`} hidden={tab !== "history"} className="min-h-0 flex-1 overflow-y-auto p-3">
        {tab === "history" ? <HistoryTab reviews={reviews} /> : null}
      </div>
    </aside>
  );
}

/** Stakeholder-agent answers pinned from the Ask Agents chat are stored as comments with this mark. */
const PIN_MARK = "📌 ";

function EvidenceTab({
  active,
  simulationId,
  requirement,
  review,
  graph,
  project,
  graphLoading,
}: {
  active: boolean;
  simulationId: string;
  requirement: ReportRequirement | undefined;
  review: RequirementReview | undefined;
  graph: GraphData;
  project: Project | null;
  graphLoading: boolean;
}) {
  const { t } = useT();
  const postId = postIdOf(requirement?.thread_id);
  const cacheKey = `${simulationId}:${postId}`;
  const [transcripts, setTranscripts] = useState(new Map<string, TranscriptUtterance[] | null>());
  const pending = useRef(new Set<string>());
  const utterances = transcripts.get(cacheKey);

  useEffect(() => {
    if (!active || postId === null || utterances !== undefined || pending.current.has(cacheKey)) return;
    pending.current.add(cacheKey);
    lookupTranscript(simulationId, postId)
      .catch(() => null)
      .then((items) => {
        pending.current.delete(cacheKey);
        setTranscripts((current) => new Map(current).set(cacheKey, items));
      });
  }, [active, cacheKey, postId, simulationId, utterances]);

  function retryTranscript() {
    setTranscripts((current) => {
      const next = new Map(current);
      next.delete(cacheKey);
      return next;
    });
  }

  const pins = (review?.comments ?? []).filter((c) => c.text.startsWith(PIN_MARK));

  return (
    <div className="flex min-h-[28rem] flex-1 flex-col gap-4 xl:min-h-0">
      {/* Reserve more canvas space on narrow screens where the graph header wraps. */}
      <KnowledgePane
        graph={graph}
        project={project}
        loading={graphLoading}
        hideLegend
        focusMaxZoom={1.35}
        className="flex min-h-0 flex-[3] basis-0 xl:flex-1 [&>*]:min-h-0!"
      />

      <div className="min-h-0 flex-[2] basis-0 space-y-4 overflow-y-auto xl:flex-1">

        {pins.length > 0 ? (
          <section>
            <p className="flex items-center gap-1.5 pb-2 text-[10px] font-semibold uppercase tracking-widest text-muted-foreground">
              <Pin className="size-3" aria-hidden />
              {t("step5.evidence.pinned")}
            </p>
            <ol className="space-y-2">
              {pins.map((pin, index) => {
                const [speaker, ...rest] = pin.text.slice(PIN_MARK.length).split(": ");
                return (
                  <li
                    key={`${pin.at}-${index}`}
                    className="rounded-lg border border-primary/25 bg-primary/5 p-2.5 text-xs"
                  >
                    <p className="font-semibold text-primary">{speaker}</p>
                    <p className="mt-1 whitespace-pre-wrap leading-relaxed text-foreground/85">{rest.join(": ")}</p>
                  </li>
                );
              })}
            </ol>
          </section>
        ) : null}

        <section>
          <p className="pb-2 text-[10px] font-semibold uppercase tracking-widest text-muted-foreground">
            {t("step5.evidence.meeting")}
          </p>
          {!requirement ? (
            <p className="text-xs text-muted-foreground">{t("step5.evidence.pick")}</p>
          ) : postId === null ? (
            <p className="text-xs text-muted-foreground">{t("step5.evidence.noThread")}</p>
          ) : utterances === undefined ? (
            <Loader2 className="size-4 animate-spin text-muted-foreground" aria-label={t("step5.loading")} />
          ) : utterances === null ? (
            <div className="flex flex-wrap items-center gap-2">
              <p className="text-xs text-destructive">{t("step5.evidence.failed")}</p>
              <Button size="xs" variant="outline" onClick={retryTranscript}>{t("step5.evidence.retry")}</Button>
            </div>
          ) : utterances.length === 0 ? (
            <p className="text-xs text-muted-foreground">{t("step5.evidence.empty")}</p>
          ) : (
            <ol className="space-y-2">
              {utterances.map((u) => {
                const role = roleStyle(u.role, u.agent_id);
                const action = ACTION_CONFIG[u.action as SrsActionType];
                return (
                  <li key={u.rowid} className="rounded-lg border border-border/70 bg-background/60 p-2.5 text-xs">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className={cn("size-1.5 rounded-full", role.dot)} aria-hidden />
                      <span className={cn("font-semibold", role.text)}>{u.speaker}</span>
                      <span className="text-muted-foreground">· {roleLabel(u.role)}</span>
                      {action ? (
                        <span className={cn("ml-auto rounded-md border px-1.5 py-0.5 text-[10px]", action.badgeClass)}>
                          {t(ACTION_LABEL_KEY[u.action as SrsActionType])}
                        </span>
                      ) : null}
                    </div>
                    <p className="mt-1.5 leading-relaxed text-foreground/85">{u.content}</p>
                    {u.evidence ? (
                      <blockquote className="mt-1.5 flex items-start gap-1.5 border-l-2 border-border pl-2 text-muted-foreground">
                        {u.evidence_verified === false ? (
                          <CircleAlert className="mt-0.5 size-3 shrink-0 text-amber-500" aria-label={t("step5.evidence.unverified")} />
                        ) : (
                          <CheckCircle2 className="mt-0.5 size-3 shrink-0 text-chart-3" aria-label={t("step5.evidence.verified")} />
                        )}
                        <span>{u.evidence}</span>
                      </blockquote>
                    ) : null}
                    <p className="mt-1 font-mono text-[10px] text-muted-foreground">[R:{u.rowid}]</p>
                  </li>
                );
              })}
            </ol>
          )}
        </section>
      </div>
    </div>
  );
}

function CommentsTab({
  review,
  locked,
  busy,
  onComment,
}: {
  review: RequirementReview | undefined;
  locked: boolean;
  busy: boolean;
  onComment: (text: string) => Promise<boolean>;
}) {
  const { t, locale } = useT();
  const [text, setText] = useState("");

  if (!review) return <p className="text-xs text-muted-foreground">{t("step5.evidence.pick")}</p>;

  return (
    <div className="space-y-3">
      <p className="font-mono text-[11px] font-semibold text-primary">{review.req_id}</p>
      {review.comments.length === 0 ? (
        <p className="text-xs text-muted-foreground">{t("step5.comments.empty")}</p>
      ) : (
        <ol className="space-y-2">
          {review.comments.map((comment, index) => (
            <li key={`${comment.at}-${index}`} className="rounded-lg border border-border/70 bg-background/60 p-2.5 text-xs">
              <p className="flex justify-between gap-2 font-mono text-[10px] text-muted-foreground">
                <span>{comment.author}</span>
                <span>{formatTime(comment.at, locale)}</span>
              </p>
              <p className="mt-1 whitespace-pre-wrap leading-relaxed">{comment.text}</p>
            </li>
          ))}
        </ol>
      )}
      {locked ? null : (
        <div className="space-y-2">
          <Textarea
            value={text}
            onChange={(event) => setText(event.target.value)}
            placeholder={t("step5.comments.placeholder")}
            aria-label={t("step5.comments.placeholder")}
            className="min-h-20 text-sm"
          />
          <div className="flex justify-end">
            <Button
              size="sm"
              disabled={busy || !text.trim()}
              onClick={async () => {
                if (await onComment(text.trim())) setText("");
              }}
            >
              {t("step5.comments.add")}
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}

function HistoryTab({ reviews }: { reviews: ReviewState | null }) {
  const { t, locale } = useT();
  const { report } = useSrsSync();
  const { refreshVersions } = report;

  useEffect(() => {
    void refreshVersions();
  }, [refreshVersions]);

  const milestones = [
    { key: "submitted", at: reviews?.submitted_at },
    {
      key: "approved",
      at: reviews?.approved_at,
      detail: reviews?.approved_version ? `v${reviews.approved_version} · ${reviews.approved_by ?? ""}` : "",
    },
  ];

  return (
    <div className="space-y-4">
      <section>
        <p className="pb-2 text-[10px] font-semibold uppercase tracking-widest text-muted-foreground">
          {t("step5.history.review")}
        </p>
        <ul className="space-y-1 text-xs">
          {milestones.map((m) => (
            <li key={m.key} className="flex justify-between gap-2">
              <span>{t(`step5.history.${m.key}`)}</span>
              <span className="font-mono text-[11px] text-muted-foreground">
                {formatTime(m.at, locale)} {m.at && m.detail ? `· ${m.detail}` : ""}
              </span>
            </li>
          ))}
        </ul>
      </section>
      <section>
        <p className="pb-2 text-[10px] font-semibold uppercase tracking-widest text-muted-foreground">
          {t("step5.history.versions")}
        </p>
        <ol className="space-y-1 text-xs">
          {report.versions.map((v) => (
            <li key={v.version} className="flex items-center justify-between gap-2">
              <span className="font-mono font-semibold">
                v{v.version}
                {reviews?.approved_version === v.version ? (
                  <span className="ml-1.5 rounded bg-chart-3/15 px-1 text-[10px] text-chart-3">{t("notifications.baseline")}</span>
                ) : null}
              </span>
              <span className="text-muted-foreground">
                {t(`step5.history.source.${v.source}`)} · {formatTime(v.saved_at, locale)}
              </span>
            </li>
          ))}
        </ol>
      </section>
    </div>
  );
}
