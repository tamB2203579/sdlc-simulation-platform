"use client";

/**
 * Review & Baseline Sign-off workspace (phase 05).
 *
 *   centre  a table of every requirement under review, filtered by review status, verification
 *           errors and criticality; a row opens its review card
 *   right   evidence / comments / history of the selected requirement
 *
 * The document comes from the same `SrsSyncProvider` as the report workspace,
 * so the outline, the markdown and the graph focus behave the same way. Review
 * state lives in the backend (`reviews.json`); every decision sends the version
 * it was made on, and a stale one reloads the document instead of overwriting.
 */

import { useCallback, useEffect, useMemo, useState } from "react";
import Image from "next/image";
import Link from "next/link";
import { ArrowLeft, Bot, Loader2, Save, Sparkles, TriangleAlert, Undo2 } from "lucide-react";
import { toast } from "sonner";

import { ApiError } from "@/api/client";
import { getGraphData } from "@/api/graph";
import { getProject } from "@/api/projects";
import {
  getReviews,
  getVerification,
  reviewRequirement,
  type RequirementReviewStatus,
  type ReviewState,
  type Verification,
} from "@/api/report";
import { getSimulation, type AgentProfile } from "@/api/simulation";
import { LanguageToggle } from "@/components/common/language-toggle";
import type { GraphData } from "@/components/graph";
import { SrsSyncProvider, useSrsSync } from "@/components/step4/srs-sync-context";
import { ExportArtifactsDropdown } from "@/components/step4/export-artifacts-dropdown";
import { AgentDock, type DockMode } from "@/components/step5/agent-dock";
import { RequirementReviewCard } from "@/components/step5/requirement-review-card";
import type { AskFocus } from "@/components/step5/stakeholder-chat";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ReviewBulkBar } from "@/components/step5/review-bulk-bar";
import { ReviewSidePanel } from "@/components/step5/review-side-panel";
import {
  matchesFilters,
  NO_FILTERS,
  RequirementsTable,
  type RequirementFilters,
  type RequirementRow,
} from "@/components/step5/requirements-table";
import { ReviewTopbarActions } from "@/components/step5/review-topbar-actions";
import { APP_NAME } from "@/lib/constants";
import { mapGraphData } from "@/lib/graph-data";
import { useT } from "@/lib/i18n";
import { nextFreeId, requirementBlock } from "@/lib/report/review";
import type { Project } from "@/lib/types";

const EMPTY_GRAPH: GraphData = { nodes: [], links: [] };

export function Step5Workspace({ simulationId }: { simulationId: string }) {
  return (
    <SrsSyncProvider simulationId={simulationId}>
      <Step5WorkspaceBody simulationId={simulationId} />
    </SrsSyncProvider>
  );
}

function Step5WorkspaceBody({ simulationId }: { simulationId: string }) {
  const { t } = useT();
  const { report, clauseRequest, focusGraph, injectAgent, resolveNodeIds, setActiveRequirementId, setGraphNodes } =
    useSrsSync();
  const { reportId, version, requirements, savedMarkdown, phase, reload, dirty } = report;
  // Rewrites applied from the report agent stay a draft until saved; show them meanwhile.
  const shownMarkdown = dirty ? report.markdown : savedMarkdown;

  const [graph, setGraph] = useState<GraphData>(EMPTY_GRAPH);
  const [project, setProject] = useState<Project | null>(null);
  const [graphLoading, setGraphLoading] = useState(true);
  const [reviews, setReviews] = useState<ReviewState | null>(null);
  const [verification, setVerification] = useState<Verification | null>(null);
  const [filters, setFilters] = useState<RequirementFilters>(NO_FILTERS);
  const [selectedReqId, setSelectedReqId] = useState<string | null>(null);
  const [busyReqId, setBusyReqId] = useState<string | null>(null);
  const [checkedIds, setCheckedIds] = useState<Set<string>>(new Set());
  const [bulkBusy, setBulkBusy] = useState(false);
  const [simIds, setSimIds] = useState<{ projectId?: string; graphId?: string }>({});
  // The dock mounts on first open and then only hides, so its conversations survive closing.
  const [dock, setDock] = useState<{ open: boolean; mode: DockMode; mounted: boolean }>({
    open: false,
    mode: "report",
    mounted: false,
  });
  const [askFocus, setAskFocus] = useState<AskFocus | null>(null);
  const [savingDraft, setSavingDraft] = useState(false);
  const openDock = useCallback((mode: DockMode) => setDock({ open: true, mode, mounted: true }), []);

  // R opens the report agent, A the stakeholder agents, Esc closes the dock (never while typing).
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      const target = event.target;
      if (target instanceof Element && target.closest("input, textarea, select, [contenteditable='true']")) return;
      if (event.metaKey || event.ctrlKey || event.altKey) return;
      if (event.key === "Escape") setDock((d) => ({ ...d, open: false }));
      else if (event.key === "r" || event.key === "R") openDock("report");
      else if (event.key === "a" || event.key === "A") openDock("ask");
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [openDock]);

  // Project + graph behind the simulation, for the evidence pane.
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const sim = await getSimulation(simulationId);
        if (!cancelled) setSimIds({ projectId: sim.project_id || undefined, graphId: sim.graph_id ?? undefined });
        if (!sim.project_id) return;
        const [proj, data] = await Promise.all([
          getProject(sim.project_id).catch(() => null),
          getGraphData(sim.project_id).catch(() => null),
        ]);
        if (cancelled) return;
        setProject(proj);
        const mapped = data ? mapGraphData(data) : EMPTY_GRAPH;
        setGraph(mapped);
        setGraphNodes(mapped.nodes);
      } catch {
        /* evidence falls back to the meeting transcript */
      } finally {
        if (!cancelled) setGraphLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [setGraphNodes, simulationId]);

  // Review state + verification follow the current version.
  useEffect(() => {
    if (!reportId || phase !== "completed") return;
    let cancelled = false;
    Promise.all([getReviews(reportId), getVerification(reportId).catch(() => null)])
      .then(([state, verify]) => {
        if (cancelled) return;
        setReviews(state);
        setVerification(verify);
      })
      .catch(() => !cancelled && toast.error(t("step5.loadFailed")));
    return () => {
      cancelled = true;
    };
  }, [phase, reportId, t, version]);

  const reviewById = useMemo(
    () => new Map((reviews?.requirements ?? []).map((r) => [r.req_id, r])),
    [reviews],
  );
  const requirementById = useMemo(
    () => new Map(requirements.map((r) => [r.req_id, r])),
    [requirements],
  );

  /** One row per requirement under review, in document order, with its verification findings counted. */
  const allRows = useMemo<RequirementRow[]>(() => {
    const findings = verification?.version === version ? verification.findings : [];
    return (reviews?.requirements ?? []).map((review) => {
      const requirement = requirementById.get(review.req_id);
      const own = findings.filter((f) => f.req_id === review.req_id);
      return {
        id: review.req_id,
        title: requirement?.title,
        statement: review.statement ?? requirement?.statement,
        priority: requirement?.priority,
        status: review.status,
        errors: own.filter((f) => f.severity === "error").length,
        warnings: own.filter((f) => f.severity !== "error").length,
      };
    });
  }, [requirementById, reviews, verification, version]);
  const rows = useMemo(() => allRows.filter((row) => matchesFilters(row, filters)), [allRows, filters]);
  const priorities = useMemo(
    () => [...new Set(allRows.map((row) => row.priority).filter((p): p is string => Boolean(p)))],
    [allRows],
  );

  // Scroll to a requirement row once it has rendered.
  const [scrollTarget, setScrollTarget] = useState<string | null>(null);
  useEffect(() => {
    if (!scrollTarget) return;
    const frame = requestAnimationFrame(() => {
      document.getElementById(`review-${scrollTarget}`)?.scrollIntoView({ behavior: "smooth", block: "center" });
      setScrollTarget(null);
    });
    return () => cancelAnimationFrame(frame);
  }, [scrollTarget]);

  /** Show a requirement even when the filters would hide it. */
  const reveal = (reqId: string) => {
    const row = allRows.find((r) => r.id === reqId);
    if (row && !matchesFilters(row, filters)) setFilters(NO_FILTERS);
    setScrollTarget(reqId);
  };

  const selectRequirement = useCallback(
    (reqId: string) => {
      setSelectedReqId(reqId);
      setActiveRequirementId(reqId);
      focusGraph(resolveNodeIds(reqId));
    },
    [focusGraph, resolveNodeIds, setActiveRequirementId],
  );

  // A graph node clicked in the evidence pane opens its requirement.
  const [seenClause, setSeenClause] = useState(clauseRequest);
  if (clauseRequest !== seenClause) {
    setSeenClause(clauseRequest);
    if (clauseRequest) {
      setSelectedReqId(clauseRequest.reqId);
      reveal(clauseRequest.reqId);
    }
  }

  const handleError = useCallback(
    (error: unknown) => {
      const current =
        error instanceof ApiError && error.status === 409
          ? (error.details as { data?: { current_version?: number } } | undefined)?.data?.current_version
          : undefined;
      if (current !== undefined) {
        toast.warning(t("step5.conflict", { version: current }));
        reload();
        return;
      }
      toast.error(error instanceof Error ? error.message : t("step5.actionFailed"));
    },
    [reload, t],
  );

  const decide = async (reqId: string, status: RequirementReviewStatus, comment?: string) => {
    if (!reportId) return false;
    setBusyReqId(reqId);
    try {
      setReviews(await reviewRequirement(reportId, reqId, status, version, comment));
      return true;
    } catch (error) {
      handleError(error);
      return false;
    } finally {
      setBusyReqId(null);
    }
  };

  // shortcut: one PUT per requirement, sequential; add a bulk endpoint if documents grow to hundreds of requirements.
  const decideMany = async (status: RequirementReviewStatus, comment?: string) => {
    if (!reportId) return false;
    setBulkBusy(true);
    try {
      for (const id of checkedIds) {
        if (!reviewById.has(id)) continue;
        setReviews(await reviewRequirement(reportId, id, status, version, comment));
      }
      setCheckedIds(new Set());
      return true;
    } catch (error) {
      handleError(error);
      return false;
    } finally {
      setBulkBusy(false);
    }
  };

  /** Send a passage to the report agent as a rewrite request and open the dock. */
  const refine = (text: string, reqIds: string[], prompt: string, instruction?: string) => {
    injectAgent({
      id: crypto.randomUUID(),
      prompt,
      selection: { text: text.slice(0, 8000), reqIds: reqIds.slice(0, 20), intent: "rewrite", instruction },
    });
    openDock("report");
  };

  /** The reviewer's own request leads; verification errors are always added so the fix covers them too. */
  const refineRequirement = (id: string, request: string) => {
    const errors = (verification?.version === version ? verification.findings : [])
      .filter((f) => f.req_id === id && f.severity === "error")
      .map((f) => `${f.code}: ${f.message}`);
    const block = requirementBlock(shownMarkdown, id) ?? requirementById.get(id)?.statement ?? id;
    const fix = errors.length
      ? t("step5.agent.fixInstruction", { errors: errors.join("; "), next: nextFreeId(id, requirements) })
      : "";
    const instruction = [request, fix].filter(Boolean).join("\n") || undefined;
    const prompt = request
      ? `${id}: ${request}`
      : t(errors.length ? "step5.agent.fixPrompt" : "step5.agent.refinePrompt", { id });
    refine(block, [id], prompt, instruction);
  };

  /**
   * Send every requirement with verification errors to the report agent, in requests within the
   * selection limits; the chat pane runs them one after another and each yields one proposal per
   * requirement for the reviewer to apply.
   */
  const fixAllErrors = () => {
    const errorsById = new Map<string, string[]>();
    for (const f of verification?.version === version ? verification.findings : []) {
      if (f.severity !== "error" || !f.req_id) continue;
      errorsById.set(f.req_id, [...(errorsById.get(f.req_id) ?? []), `${f.code}: ${f.message}`]);
    }
    // Ten unused ids per compound requirement, so split-offs in different requests never collide.
    const nextBySeries = new Map<string, number>();
    const items: { id: string; block: string; line: string }[] = [];
    for (const [id, errors] of errorsById) {
      const block = requirementBlock(shownMarkdown, id);
      if (!block) continue;
      let line = `- ${id}: ${errors.join("; ")}`;
      if (errors.some((e) => e.startsWith("compound"))) {
        const series = id.replace(/\d+$/, "");
        const start = nextBySeries.get(series) ?? Number(nextFreeId(id, requirements).slice(series.length));
        nextBySeries.set(series, start + 10);
        line += ` (${t("step5.agent.splitFrom", { next: `${series}${String(start).padStart(3, "0")}` })})`;
      }
      items.push({ id, block, line });
    }
    if (!items.length) {
      toast.info(t("step5.agent.fixAllNone"));
      return;
    }
    // Stay inside the agent's selection limits: 20 ids, 8000 characters, a 2000-character instruction.
    const batches: (typeof items)[] = [];
    let batch: typeof items = [];
    const size = (list: typeof items) => ({
      text: list.reduce((n, i) => n + i.block.length + 7, 0),
      lines: list.reduce((n, i) => n + i.line.length + 1, 0),
    });
    for (const item of items) {
      const grown = size([...batch, item]);
      if (batch.length && (batch.length >= 20 || grown.text > 7500 || grown.lines > 1300)) {
        batches.push(batch);
        batch = [];
      }
      batch.push(item);
    }
    if (batch.length) batches.push(batch);

    for (const group of batches) {
      const ids = group.map((i) => i.id);
      injectAgent({
        id: crypto.randomUUID(),
        prompt: t("step5.agent.fixAllPrompt", { ids: ids.join(", ") }),
        selection: {
          text: group.map((i) => i.block).join("\n\n---\n\n").slice(0, 8000),
          reqIds: ids,
          intent: "fix",
          instruction: t("step5.agent.fixAllInstruction", { errors: group.map((i) => i.line).join("\n") }).slice(0, 2000),
        },
      });
    }
    openDock("report");
    toast.success(t("step5.agent.fixAllQueued", { count: items.length, batches: batches.length }));
  };

  const askAbout = (id: string) => {
    const requirement = requirementById.get(id);
    setAskFocus({
      reqId: id,
      statement: (reviewById.get(id)?.statement ?? requirement?.statement)?.slice(0, 4000),
      threadId: requirement?.thread_id,
    });
    selectRequirement(id);
    openDock("ask");
  };

  const openFinding = (id: string) => {
    selectRequirement(id);
    reveal(id);
  };

  const saveDraft = async () => {
    setSavingDraft(true);
    const outcome = await report.save();
    setSavingDraft(false);
    if (outcome === "saved") toast.success(t("step5.draft.saved"));
    else if (outcome !== "conflict") toast.error(t("step5.draft.saveFailed"));
  };

  const pinAnswer = async (persona: AgentProfile, text: string) => {
    const id = askFocus?.reqId;
    const review = id ? reviewById.get(id) : undefined;
    if (!review) return false;
    const ok = await decide(review.req_id, review.status, `📌 ${persona.name} (${persona.role}): ${text}`.slice(0, 4000));
    if (ok) toast.success(t("step5.ask.pinnedToast", { id: review.req_id }));
    return ok;
  };

  const locked = reviews?.review_status === "approved" && reviews.approved_version === version;
  const staleBaseline =
    reviews?.review_status === "approved" && reviews.approved_version !== null && reviews.approved_version !== version;
  const selectedReview = selectedReqId ? reviewById.get(selectedReqId) : undefined;

  return (
    <div className="flex h-dvh flex-col overflow-hidden bg-background">
      <header className="relative z-40 flex h-16 shrink-0 items-center gap-4 border-b border-border/70 bg-card/85 px-6 backdrop-blur">
        <div className="flex min-w-0 flex-1 items-center gap-3">
          <Link href="/" className="flex shrink-0 items-center gap-2">
            <Image
              src="/agora-logo.png"
              alt={`${APP_NAME} logo`}
              width={32}
              height={32}
              className="size-8 rounded-md object-contain"
              priority
            />
            <span className="hidden font-heading text-xl font-bold tracking-tight md:inline">{APP_NAME}</span>
          </Link>
          <span className="hidden h-8 w-px bg-border md:block" aria-hidden />
          <div className="hidden min-w-0 md:block">
            <p className="font-mono text-[10px] font-semibold tracking-widest text-primary">
              {t("step5.phaseLabel")}
            </p>
            <p className="truncate font-heading text-sm font-semibold leading-tight">{t("step5.title")}</p>
          </div>
        </div>

        {reportId && reviews ? (
          <ReviewTopbarActions
            reportId={reportId}
            version={version}
            reviews={reviews}
            verification={verification}
            locked={locked}
            onReviews={setReviews}
            onVerification={setVerification}
            onError={handleError}
            onOpenFinding={openFinding}
            onFixAll={fixAllErrors}
          />
        ) : null}

        <div className="flex shrink-0 items-center gap-2">
          {reportId && reviews ? (
            // The signed-off baseline when there is one (with its sign-off line), else the current draft.
            <ExportArtifactsDropdown
              reportId={reportId}
              version={reviews.approved_version ?? undefined}
              historical={reviews.approved_version != null && reviews.approved_version !== version}
              label={
                reviews.approved_version
                  ? t("step5.export.baseline", { version: reviews.approved_version })
                  : t("step5.export.draft")
              }
            />
          ) : null}
          <Badge
            render={<Link href={`/simulation/${simulationId}/report`} />}
            className="h-6 bg-primary/10 px-2.5 text-primary [a]:hover:bg-primary/20"
          >
            <ArrowLeft aria-hidden />
            <span className="hidden lg:inline">{t("step5.backToReport")}</span>
          </Badge>
          <LanguageToggle />
        </div>
      </header>

      {phase === "loading" || phase === "generating" || (phase === "completed" && !reviews) ? (
        <div className="flex flex-1 items-center justify-center gap-2 text-sm text-muted-foreground">
          <Loader2 className="size-4 animate-spin" aria-hidden />
          {phase === "generating" ? t("step5.compiling") : t("step5.loading")}
        </div>
      ) : !reportId || phase !== "completed" ? (
        <div className="flex flex-1 flex-col items-center justify-center gap-3 text-sm text-muted-foreground">
          <p>{t("step5.noReport")}</p>
          <Link href={`/simulation/${simulationId}/report`} className="text-primary underline underline-offset-4">
            {t("step5.backToReport")}
          </Link>
        </div>
      ) : (
        <main className="flex min-h-0 flex-1 gap-5 p-5">
          <section className="min-h-0 min-w-0 flex-[3] overflow-y-auto">
            {dirty ? (
              <div className="sticky top-0 z-10 mb-4 flex flex-wrap items-center gap-3 rounded-xl border border-primary/30 bg-card/95 px-4 py-2.5 shadow-sm ring-1 ring-primary/10 backdrop-blur">
                <Sparkles className="size-4 shrink-0 text-primary" aria-hidden />
                <div className="min-w-0 flex-1">
                  <p className="text-sm font-medium">{t("step5.draft.title")}</p>
                  <p className="text-xs text-muted-foreground">{t("step5.draft.body")}</p>
                </div>
                <Button size="sm" variant="ghost" disabled={savingDraft} onClick={() => report.edit(savedMarkdown)}>
                  <Undo2 aria-hidden />
                  {t("step5.draft.discard")}
                </Button>
                <Button size="sm" disabled={savingDraft} onClick={() => void saveDraft()}>
                  {savingDraft ? <Loader2 className="animate-spin" aria-hidden /> : <Save aria-hidden />}
                  {t("step5.draft.save", { version: version + 1 })}
                </Button>
              </div>
            ) : null}
            {staleBaseline ? (
              <p className="mb-4 flex items-center gap-2 rounded-lg border border-amber-400/50 bg-amber-400/10 px-3 py-2 text-xs text-amber-700 dark:text-amber-400">
                <TriangleAlert className="size-3.5 shrink-0" aria-hidden />
                {t("step5.staleBaseline", { approved: reviews!.approved_version!, version })}
              </p>
            ) : null}

            <h2 className="mb-3 font-mono text-[10px] font-semibold uppercase tracking-widest text-muted-foreground">
              {t("step5.requirementsHeading", { count: allRows.length })}
            </h2>
            {allRows.length ? (
              <div className="space-y-3 pb-4">
                {locked ? null : (
                  <ReviewBulkBar
                    chapterIds={rows.map((row) => row.id)}
                    selected={checkedIds}
                    busy={bulkBusy || dirty}
                    onSelectionChange={setCheckedIds}
                    onDecide={decideMany}
                  />
                )}
                <RequirementsTable
                  rows={rows}
                  total={allRows.length}
                  priorities={priorities}
                  filters={filters}
                  onFiltersChange={setFilters}
                  selectedId={selectedReqId}
                  onSelect={(id) => (id ? selectRequirement(id) : setSelectedReqId(null))}
                  checked={checkedIds}
                  onCheckedChange={
                    locked
                      ? undefined
                      : (id, on) =>
                          setCheckedIds((prev) => {
                            const next = new Set(prev);
                            if (on) next.add(id);
                            else next.delete(id);
                            return next;
                          })
                  }
                  renderDetail={(id) => (
                    <RequirementReviewCard
                      requirement={requirementById.get(id)}
                      review={reviewById.get(id)!}
                      findings={(verification?.version === version ? verification.findings : []).filter(
                        (f) => f.req_id === id,
                      )}
                      selected
                      locked={locked}
                      busy={busyReqId === id || bulkBusy}
                      onSelect={() => selectRequirement(id)}
                      draft={dirty}
                      onRefine={(request) => refineRequirement(id, request)}
                      onAsk={() => askAbout(id)}
                      onDecide={(status, comment) => decide(id, status, comment)}
                    />
                  )}
                />
              </div>
            ) : (
              <p className="text-xs text-muted-foreground">{t("step5.noRequirements")}</p>
            )}
          </section>

          <ReviewSidePanel
            simulationId={simulationId}
            requirement={selectedReqId ? requirementById.get(selectedReqId) : undefined}
            review={selectedReview}
            reviews={reviews}
            graph={graph}
            project={project}
            graphLoading={graphLoading}
            locked={locked}
            busy={busyReqId === selectedReqId}
            onComment={(text) =>
              selectedReview ? decide(selectedReview.req_id, selectedReview.status, text) : Promise.resolve(false)
            }
            className="hidden min-w-0 flex-[2] xl:flex"
          />
        </main>
      )}

      {dock.mounted ? (
        <AgentDock
          open={dock.open}
          mode={dock.mode}
          onModeChange={(mode) => setDock((d) => ({ ...d, mode }))}
          onClose={() => setDock((d) => ({ ...d, open: false }))}
          simulationId={simulationId}
          projectId={simIds.projectId}
          graphId={simIds.graphId}
          askFocus={askFocus}
          onClearAskFocus={() => setAskFocus(null)}
          onPin={locked || !askFocus ? null : pinAnswer}
        />
      ) : null}
      {phase === "completed" && !dock.open ? (
        <button
          type="button"
          onClick={() => openDock(dock.mode)}
          className="fixed bottom-5 right-5 z-40 inline-flex items-center gap-2 rounded-full bg-primary px-4 py-2.5 text-sm font-medium text-primary-foreground shadow-lg ring-1 ring-primary/30 transition-transform hover:-translate-y-0.5"
        >
          <Bot className="size-4" aria-hidden />
          {t("step5.dock.launcher")}
          <kbd className="rounded bg-primary-foreground/20 px-1 font-mono text-[10px]">R</kbd>
        </button>
      ) : null}
    </div>
  );
}
