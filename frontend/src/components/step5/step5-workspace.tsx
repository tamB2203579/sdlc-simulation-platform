"use client";

/**
 * Review & Baseline Sign-off workspace (phase 05).
 *
 *   left    SRS outline with a review status per chapter
 *   centre  the selected chapter (read-only) and a review card per requirement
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
import { ArrowLeft, Bot, Loader2, PanelRightClose, PanelRightOpen, Save, Sparkles, TriangleAlert, Undo2 } from "lucide-react";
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
import { SrsMarkdown } from "@/components/step4/srs-markdown";
import { SrsOutlineTree } from "@/components/step4/srs-outline-tree";
import { SrsSyncProvider, useSrsSync } from "@/components/step4/srs-sync-context";
import { AgentDock, type DockMode } from "@/components/step5/agent-dock";
import { RefineRequestBox } from "@/components/step5/refine-request-box";
import { RequirementReviewCard } from "@/components/step5/requirement-review-card";
import type { AskFocus } from "@/components/step5/stakeholder-chat";
import { Button } from "@/components/ui/button";
import { ReviewBulkBar } from "@/components/step5/review-bulk-bar";
import { ReviewSidePanel } from "@/components/step5/review-side-panel";
import { ReviewStatusBadge } from "@/components/step5/review-status";
import { ReviewTopbarActions } from "@/components/step5/review-topbar-actions";
import { APP_NAME } from "@/lib/constants";
import { mapGraphData } from "@/lib/graph-data";
import { useT } from "@/lib/i18n";
import { nextFreeId, reqIdsIn, requirementBlock, sectionStatus } from "@/lib/report/review";
import { splitBySections } from "@/lib/report/split-markdown";
import type { Project } from "@/lib/types";
import { cn } from "@/lib/utils";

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
  const { reportId, version, sections, requirements, savedMarkdown, phase, reload, dirty } = report;
  // Rewrites applied from the report agent stay a draft until saved; show them meanwhile.
  const shownMarkdown = dirty ? report.markdown : savedMarkdown;

  const [graph, setGraph] = useState<GraphData>(EMPTY_GRAPH);
  const [project, setProject] = useState<Project | null>(null);
  const [graphLoading, setGraphLoading] = useState(true);
  const [reviews, setReviews] = useState<ReviewState | null>(null);
  const [verification, setVerification] = useState<Verification | null>(null);
  const [anchor, setAnchor] = useState<string | null>(null);
  const [selectedReqId, setSelectedReqId] = useState<string | null>(null);
  const [busyReqId, setBusyReqId] = useState<string | null>(null);
  const [panelOpen, setPanelOpen] = useState(true);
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

  /** Chapter anchor → markdown and the reviewable requirement ids in it. */
  const chapters = useMemo(() => {
    const map = new Map<string, { markdown: string; reqIds: string[] }>();
    for (const chunk of splitBySections(shownMarkdown, sections)) {
      if (!chunk.anchor) continue;
      map.set(chunk.anchor, {
        markdown: chunk.markdown,
        reqIds: reqIdsIn(chunk.markdown).filter((id) => reviewById.has(id)),
      });
    }
    return map;
  }, [reviewById, shownMarkdown, sections]);

  const firstWithReqs = sections.find((s) => (chapters.get(s.anchor)?.reqIds.length ?? 0) > 0);
  const activeAnchor = anchor ?? firstWithReqs?.anchor ?? sections[0]?.anchor ?? null;
  const chapter = activeAnchor ? chapters.get(activeAnchor) : undefined;

  /** The chapter that defines a requirement: the first one listing it (later ones, like traceability, only reference it). */
  const chapterOf = (reqId: string) => {
    for (const [key, value] of chapters) if (value.reqIds.includes(reqId)) return key;
    return null;
  };

  // Scroll to a requirement card once its chapter has rendered.
  const [scrollTarget, setScrollTarget] = useState<string | null>(null);
  useEffect(() => {
    if (!scrollTarget) return;
    const frame = requestAnimationFrame(() => {
      document.getElementById(`review-${scrollTarget}`)?.scrollIntoView({ behavior: "smooth", block: "center" });
      setScrollTarget(null);
    });
    return () => cancelAnimationFrame(frame);
  }, [activeAnchor, scrollTarget]);

  const selectRequirement = useCallback(
    (reqId: string) => {
      setSelectedReqId(reqId);
      setActiveRequirementId(reqId);
      focusGraph(resolveNodeIds(reqId));
    },
    [focusGraph, resolveNodeIds, setActiveRequirementId],
  );

  // A graph node clicked in the evidence pane opens its requirement's chapter.
  const [seenClause, setSeenClause] = useState(clauseRequest);
  if (clauseRequest !== seenClause) {
    setSeenClause(clauseRequest);
    if (clauseRequest) {
      const home = chapterOf(clauseRequest.reqId);
      if (home) setAnchor(home);
      setSelectedReqId(clauseRequest.reqId);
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

  const [sectionRefineOpen, setSectionRefineOpen] = useState(false);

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
    const home = chapterOf(id);
    if (home) setAnchor(home);
    selectRequirement(id);
    setScrollTarget(id);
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
          />
        ) : null}

        <div className="flex shrink-0 items-center gap-2">
          <Link
            href={`/simulation/${simulationId}/report`}
            className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
          >
            <ArrowLeft className="size-3.5" aria-hidden />
            <span className="hidden lg:inline">{t("step5.backToReport")}</span>
          </Link>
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
          <SrsOutlineTree
            sections={sections}
            activeAnchor={activeAnchor}
            onSelect={setAnchor}
            renderBadge={(section) => {
              const ids = chapters.get(section.anchor)?.reqIds ?? [];
              const status = sectionStatus(ids.map((id) => reviewById.get(id)!.status));
              return status ? <ReviewStatusBadge status={status} plain /> : null;
            }}
            className="hidden w-64 shrink-0 rounded-xl border border-border/80 bg-card ring-1 ring-foreground/5 lg:block"
          />

          <section className="min-h-0 min-w-0 flex-1 overflow-y-auto">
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

            {chapter ? (
              <div className="rounded-xl border border-border/80 bg-card p-5 ring-1 ring-foreground/5">
                {locked ? null : (
                  <div className="-mt-1 mb-2 space-y-2">
                    <div className="flex justify-end">
                      <Button
                        size="sm"
                        variant="ghost"
                        aria-expanded={sectionRefineOpen}
                        className="text-muted-foreground hover:text-primary"
                        onClick={() => setSectionRefineOpen((open) => !open)}
                      >
                        <Sparkles aria-hidden />
                        {t("step5.agent.refineSection")}
                      </Button>
                    </div>
                    {sectionRefineOpen ? (
                      <RefineRequestBox
                        onCancel={() => setSectionRefineOpen(false)}
                        onSubmit={(request) => {
                          setSectionRefineOpen(false);
                          const title = sections.find((s) => s.anchor === activeAnchor)?.title ?? "";
                          refine(
                            chapter.markdown,
                            chapter.reqIds,
                            request ? `${title}: ${request}` : t("step5.agent.sectionPrompt", { title }),
                            request || undefined,
                          );
                        }}
                      />
                    ) : null}
                  </div>
                )}
                <SrsMarkdown
                  markdown={chapter.markdown}
                  sections={sections}
                  activeReqId={selectedReqId}
                  onReqClick={(id) => {
                    selectRequirement(id);
                    document.getElementById(`review-${id}`)?.scrollIntoView({ behavior: "smooth", block: "center" });
                  }}
                />
              </div>
            ) : null}

            <h2 className="mb-3 mt-6 font-mono text-[10px] font-semibold uppercase tracking-widest text-muted-foreground">
              {t("step5.requirementsHeading", { count: chapter?.reqIds.length ?? 0 })}
            </h2>
            {chapter?.reqIds.length ? (
              <div className="space-y-3 pb-4">
                {locked ? null : (
                  <ReviewBulkBar
                    chapterIds={chapter.reqIds}
                    selected={checkedIds}
                    busy={bulkBusy || dirty}
                    onSelectionChange={setCheckedIds}
                    onDecide={decideMany}
                  />
                )}
                {chapter.reqIds.map((id) => (
                  <RequirementReviewCard
                    key={id}
                    requirement={requirementById.get(id)}
                    review={reviewById.get(id)!}
                    findings={(verification?.version === version ? verification.findings : []).filter(
                      (f) => f.req_id === id,
                    )}
                    selected={selectedReqId === id}
                    locked={locked}
                    busy={busyReqId === id || bulkBusy}
                    onSelect={() => selectRequirement(id)}
                    draft={dirty}
                    onRefine={(request) => refineRequirement(id, request)}
                    onAsk={() => askAbout(id)}
                    checked={checkedIds.has(id)}
                    onCheckedChange={
                      locked
                        ? undefined
                        : (on) =>
                            setCheckedIds((prev) => {
                              const next = new Set(prev);
                              if (on) next.add(id);
                              else next.delete(id);
                              return next;
                            })
                    }
                    onDecide={(status, comment) => decide(id, status, comment)}
                  />
                ))}
              </div>
            ) : (
              <p className="text-xs text-muted-foreground">{t("step5.noRequirements")}</p>
            )}
          </section>

          <button
            type="button"
            onClick={() => setPanelOpen((open) => !open)}
            aria-label={t(panelOpen ? "step5.panel.hide" : "step5.panel.show")}
            className="hidden self-start rounded-md p-1.5 text-muted-foreground hover:bg-muted hover:text-foreground xl:block"
          >
            {panelOpen ? <PanelRightClose className="size-4" /> : <PanelRightOpen className="size-4" />}
          </button>
          <ReviewSidePanel
            simulationId={simulationId}
            reportId={reportId}
            version={version}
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
            className={cn("hidden w-[400px] shrink-0 xl:flex", !panelOpen && "xl:hidden")}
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
