"use client";

/**
 * Right panel of the review step, for the selected requirement:
 *   Evidence  the knowledge-graph nodes it is grounded in (the shared
 *             KnowledgePane, focused through the SRS sync context) and the
 *             meeting statements on its thread;
 *   Comments  reviewer comments, with a box to add one;
 *   History   saved SRS versions and the review milestones.
 */

import { useCallback, useEffect, useMemo, useState } from "react";
import { CheckCircle2, CircleAlert, FlaskConical, History, Loader2, MessageSquare, Pin, Quote } from "lucide-react";

import type { ReportRequirement, RequirementReview, ReviewState } from "@/api/report";
import { generateTestCases, getTestCases, testCaseStatus, type TestCase, type TestSuite } from "@/api/report";
import { lookupTranscript, type TranscriptUtterance } from "@/api/simulation";
import type { GraphData } from "@/components/graph";
import { ACTION_CONFIG, ACTION_LABEL_KEY, roleStyle, type SrsActionType } from "@/components/step3/types";
import { KnowledgePane } from "@/components/step4/knowledge-pane";
import { useSrsSync } from "@/components/step4/srs-sync-context";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { postIdOf } from "@/lib/report/review";
import { useT } from "@/lib/i18n";
import type { Project } from "@/lib/types";
import { cn } from "@/lib/utils";

type Tab = "evidence" | "comments" | "tests" | "history";

const TABS: { id: Tab; Icon: typeof Quote }[] = [
  { id: "evidence", Icon: Quote },
  { id: "comments", Icon: MessageSquare },
  { id: "tests", Icon: FlaskConical },
  { id: "history", Icon: History },
];

interface ReviewSidePanelProps {
  simulationId: string;
  reportId: string | null;
  version: number;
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

function formatTime(value: string | null | undefined): string {
  return value ? new Date(value).toLocaleString() : "—";
}

export function ReviewSidePanel({
  simulationId,
  reportId,
  version,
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
  const [tab, setTab] = useState<Tab>("evidence");

  return (
    <aside
      className={cn(
        "flex min-h-0 flex-col overflow-hidden rounded-xl border border-border/80 bg-card ring-1 ring-foreground/5",
        className,
      )}
    >
      <div role="tablist" aria-label={t("step5.panel.aria")} className="flex gap-1 border-b border-border/70 p-1.5">
        {TABS.map(({ id, Icon }) => (
          <button
            key={id}
            type="button"
            role="tab"
            aria-selected={tab === id}
            onClick={() => setTab(id)}
            className={cn(
              "inline-flex flex-1 cursor-pointer items-center justify-center gap-1.5 rounded-lg px-2 py-1.5 text-xs font-medium transition-colors",
              tab === id ? "bg-muted text-foreground" : "text-muted-foreground hover:bg-muted/50",
            )}
          >
            <Icon className="size-3.5" aria-hidden />
            {t(`step5.panel.${id}`)}
          </button>
        ))}
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto p-3">
        {tab === "evidence" ? (
          <EvidenceTab
            simulationId={simulationId}
            requirement={requirement}
            review={review}
            graph={graph}
            project={project}
            graphLoading={graphLoading}
          />
        ) : tab === "comments" ? (
          <CommentsTab review={review} locked={locked} busy={busy} onComment={onComment} />
        ) : tab === "tests" ? (
          <TestsTab reportId={reportId} version={version} reqId={review?.req_id ?? requirement?.req_id} />
        ) : (
          <HistoryTab reviews={reviews} />
        )}
      </div>
    </aside>
  );
}

/** Acceptance test cases of the selected requirement, with a button to generate the whole suite. */
function TestsTab({
  reportId,
  version,
  reqId,
}: {
  reportId: string | null;
  version: number;
  reqId: string | undefined;
}) {
  const { t } = useT();
  const [suite, setSuite] = useState<TestSuite | null>(null);
  const [loading, setLoading] = useState(false);
  const [generating, setGenerating] = useState(false);

  useEffect(() => {
    if (!reportId) return;
    let active = true;
    setLoading(true);
    getTestCases(reportId)
      .then((s) => {
        if (active) setSuite(s);
      })
      .catch(() => {})
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [reportId, version]);

  const generate = useCallback(async () => {
    if (!reportId) return;
    setGenerating(true);
    try {
      const { task_id } = await generateTestCases(reportId);
      for (;;) {
        await new Promise((r) => setTimeout(r, 900));
        const task = await testCaseStatus(reportId, task_id);
        if (task.status === "completed" || task.status === "failed") break;
      }
      setSuite(await getTestCases(reportId));
    } catch {
      /* the empty state stays, letting the user retry */
    } finally {
      setGenerating(false);
    }
  }, [reportId]);

  const cases = useMemo(
    () => (suite && reqId ? suite.cases.filter((c) => c.req_id === reqId) : []),
    [suite, reqId],
  );

  if (!reqId) {
    return <p className="p-2 text-xs text-muted-foreground">{t("step5.tests.selectReq")}</p>;
  }

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs text-muted-foreground">
          {suite ? t("step5.tests.count", { n: cases.length }) : t("step5.tests.none")}
        </span>
        <Button size="sm" variant="outline" onClick={generate} disabled={generating || loading}>
          {generating ? (
            <Loader2 className="size-3.5 animate-spin" aria-hidden />
          ) : (
            <FlaskConical className="size-3.5" aria-hidden />
          )}
          {suite ? t("step5.tests.regenerate") : t("step5.tests.generate")}
        </Button>
      </div>

      {loading ? (
        <p className="p-2 text-xs text-muted-foreground">{t("step5.tests.loading")}</p>
      ) : suite && cases.length === 0 ? (
        <p className="p-2 text-xs text-muted-foreground">{t("step5.tests.noneForReq")}</p>
      ) : (
        cases.map((c) => <TestCaseRow key={c.case_id} tc={c} />)
      )}
    </div>
  );
}

function TestCaseRow({ tc }: { tc: TestCase }) {
  const { t } = useT();
  const rows: [string, string][] = [
    [t("step5.tests.preconditions"), tc.preconditions],
    [t("step5.tests.steps"), tc.steps],
    [t("step5.tests.expected"), tc.expected_result],
  ];
  if (tc.test_data && tc.test_data !== "TBD") rows.push([t("step5.tests.data"), tc.test_data]);
  return (
    <div className="space-y-1 rounded-lg border border-border/70 bg-muted/30 p-2.5">
      <div className="flex items-center justify-between gap-2">
        <span className="font-mono text-[11px] font-semibold">{tc.case_id}</span>
        <span className="rounded bg-primary/10 px-1.5 py-0.5 text-[10px] font-medium text-primary">
          {t(`step5.tests.method.${tc.method}`)}
        </span>
      </div>
      {rows.map(([label, value]) => (
        <p key={label} className="text-xs leading-snug">
          <span className="font-medium text-muted-foreground">{label}: </span>
          {value || "—"}
        </p>
      ))}
    </div>
  );
}

/** Stakeholder-agent answers pinned from the Ask Agents chat are stored as comments with this mark. */
const PIN_MARK = "📌 ";

function EvidenceTab({
  simulationId,
  requirement,
  review,
  graph,
  project,
  graphLoading,
}: {
  simulationId: string;
  requirement: ReportRequirement | undefined;
  review: RequirementReview | undefined;
  graph: GraphData;
  project: Project | null;
  graphLoading: boolean;
}) {
  const { t } = useT();
  const postId = postIdOf(requirement?.thread_id);
  const [loaded, setLoaded] = useState<{ postId: number; items: TranscriptUtterance[] | null } | null>(null);

  useEffect(() => {
    if (postId === null) return;
    let cancelled = false;
    lookupTranscript(simulationId, postId)
      .then((items) => !cancelled && setLoaded({ postId, items }))
      .catch(() => !cancelled && setLoaded({ postId, items: null }));
    return () => {
      cancelled = true;
    };
  }, [postId, simulationId]);

  const utterances = loaded?.postId === postId ? loaded.items : undefined;
  const pins = (review?.comments ?? []).filter((c) => c.text.startsWith(PIN_MARK));

  return (
    <div className="space-y-4">
      <KnowledgePane
        graph={graph}
        project={project}
        loading={graphLoading}
        hideLegend
        className="flex h-[320px] [&>*]:min-h-0!"
      />

      {pins.length > 0 ? (
        <section>
          <p className="flex items-center gap-1.5 pb-2 font-mono text-[10px] font-semibold uppercase tracking-widest text-muted-foreground">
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
        <p className="pb-2 font-mono text-[10px] font-semibold uppercase tracking-widest text-muted-foreground">
          {t("step5.evidence.meeting")}
        </p>
        {!requirement ? (
          <p className="text-xs text-muted-foreground">{t("step5.evidence.pick")}</p>
        ) : postId === null ? (
          <p className="text-xs text-muted-foreground">{t("step5.evidence.noThread")}</p>
        ) : utterances === undefined ? (
          <Loader2 className="size-4 animate-spin text-muted-foreground" aria-label={t("step5.loading")} />
        ) : utterances === null ? (
          <p className="text-xs text-destructive">{t("step5.evidence.failed")}</p>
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
                    <span className="text-muted-foreground">· {u.role}</span>
                    {action ? (
                      <span className={cn("ml-auto rounded-md border px-1.5 py-0.5 font-mono text-[10px]", action.badgeClass)}>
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
  const { t } = useT();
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
                <span>{formatTime(comment.at)}</span>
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
  const { t } = useT();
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
        <p className="pb-2 font-mono text-[10px] font-semibold uppercase tracking-widest text-muted-foreground">
          {t("step5.history.review")}
        </p>
        <ul className="space-y-1 text-xs">
          {milestones.map((m) => (
            <li key={m.key} className="flex justify-between gap-2">
              <span>{t(`step5.history.${m.key}`)}</span>
              <span className="font-mono text-[11px] text-muted-foreground">
                {formatTime(m.at)} {m.at && m.detail ? `· ${m.detail}` : ""}
              </span>
            </li>
          ))}
        </ul>
      </section>
      <section>
        <p className="pb-2 font-mono text-[10px] font-semibold uppercase tracking-widest text-muted-foreground">
          {t("step5.history.versions")}
        </p>
        <ol className="space-y-1 text-xs">
          {report.versions.map((v) => (
            <li key={v.version} className="flex items-center justify-between gap-2">
              <span className="font-mono font-semibold">
                v{v.version}
                {reviews?.approved_version === v.version ? (
                  <span className="ml-1.5 rounded bg-chart-3/15 px-1 text-[10px] text-chart-3">BASELINE</span>
                ) : null}
              </span>
              <span className="text-muted-foreground">
                {t(`step5.history.source.${v.source}`)} · {formatTime(v.saved_at)}
              </span>
            </li>
          ))}
        </ol>
      </section>
    </div>
  );
}
