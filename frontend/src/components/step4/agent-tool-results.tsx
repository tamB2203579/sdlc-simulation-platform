"use client";

/**
 * Rich renderings for the agent's write-capable tools.
 *
 * `rewrite_srs` returns a proposal, shown here as a word diff (or the full
 * before / after text) with an Apply button: applying replaces the exact
 * original passage in the editor's working copy, which the user then saves
 * with the editor's Save button. `generate_diagram` already
 * saved a diagram on the backend, so its watcher only tells the Design Models
 * panel to reload.
 */

import { useEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle, Check, PenLine } from "lucide-react";
import { toast } from "sonner";

import { diagramTaskStatus } from "@/api/report";
import { useSrsSync } from "@/components/step4/srs-sync-context";
import type { ToolState } from "@/components/step4/types";
import { useT } from "@/lib/i18n";
import { locatePassage } from "@/lib/report/locate-passage";
import { diffWords } from "@/lib/report/text-diff";
import { cn } from "@/lib/utils";

export interface RewriteProposal {
  proposal: true;
  scope: "section" | "passage" | "selection";
  section?: string;
  original: string;
  rewritten: string;
  summary?: string;
  /** Requirement ids present in the original but absent from the rewrite. */
  missing_req_ids?: string[];
}

export function asRewriteProposal(output: unknown): RewriteProposal | null {
  const value = output as Partial<RewriteProposal> | null;
  return value &&
    typeof value === "object" &&
    value.proposal === true &&
    typeof value.original === "string" &&
    typeof value.rewritten === "string"
    ? (value as RewriteProposal)
    : null;
}

type ApplyState = "ready" | "applied" | "missing";

/** Whether a proposal is applied, ready to apply (and where), or its original is gone from `markdown`. */
export function proposalState(markdown: string, proposal: RewriteProposal) {
  const { original, rewritten } = proposal;
  const range = original ? locatePassage(markdown, original) : null;
  // A rewrite that keeps the original inside it would still be "found" after
  // applying, so in that case the rewritten text being present means applied.
  const hasRewrite = markdown.includes(rewritten);
  const state: ApplyState =
    hasRewrite && (!range || rewritten.includes(original)) ? "applied" : range ? "ready" : "missing";
  return { state, range };
}

/** How many distinct passages "Apply all" would rewrite now, without building the result. */
export function readyProposalCount(markdown: string, proposals: RewriteProposal[]) {
  const seen = new Set<string>();
  let count = 0;
  for (const proposal of proposals) {
    if (proposal.missing_req_ids?.length || seen.has(proposal.original)) continue;
    seen.add(proposal.original);
    if (proposalState(markdown, proposal).state === "ready") count += 1;
  }
  return count;
}

/**
 * Apply every ready proposal, newest first, each original passage at most once: an older proposal
 * for a passage already rewritten no longer matches and is skipped. Proposals that drop requirement
 * ids are left for the user to apply one by one.
 */
export function applyAllProposals(markdown: string, proposals: RewriteProposal[]) {
  let next = markdown;
  let applied = 0;
  const done = new Set<string>();
  for (const proposal of [...proposals].reverse()) {
    if (done.has(proposal.original) || proposal.missing_req_ids?.length) continue;
    const { state, range } = proposalState(next, proposal);
    if (state !== "ready" || !range) continue;
    next = next.slice(0, range.start) + proposal.rewritten + next.slice(range.end);
    done.add(proposal.original);
    applied += 1;
  }
  return { markdown: next, applied };
}
type ProposalView = "diff" | "before" | "after";

const VIEWS: ProposalView[] = ["diff", "before", "after"];

export function RewriteProposalCard({ proposal }: { proposal: RewriteProposal }) {
  const { t } = useT();
  const { report } = useSrsSync();
  const [view, setView] = useState<ProposalView>("diff");
  const { original, rewritten } = proposal;
  const missingIds = proposal.missing_req_ids ?? [];

  const { state, range } = useMemo(() => proposalState(report.markdown, proposal), [proposal, report.markdown]);
  const ops = useMemo(() => diffWords(original, rewritten), [original, rewritten]);

  const scopeLabel =
    proposal.scope === "section" && proposal.section
      ? t("agent.rewrite.scopeSection", { title: proposal.section })
      : proposal.scope === "selection"
        ? t("agent.rewrite.scopeSelection")
        : t("agent.rewrite.scopePassage");

  // Applying edits the working copy only; the user keeps it with Save.
  const apply = () => {
    if (!range || state !== "ready") return;
    const markdown = report.markdown;
    report.edit(markdown.slice(0, range.start) + rewritten + markdown.slice(range.end));
    toast.success(t("agent.rewrite.appliedToast"));
  };

  return (
    <div className="w-full overflow-hidden rounded-xl border border-border bg-background/80 text-xs">
      <div className="flex items-center gap-2 border-b border-border/70 px-3 py-2">
        <PenLine className="size-3.5 shrink-0 text-primary" aria-hidden />
        <span className="font-semibold text-foreground">{t("agent.rewrite.title")}</span>
        <span className="min-w-0 truncate text-muted-foreground">· {scopeLabel}</span>
      </div>

      {proposal.summary ? (
        <p className="px-3 pt-2 leading-relaxed text-foreground/90">{proposal.summary}</p>
      ) : null}

      <div className="flex flex-col gap-2 p-3">
        <div
          role="tablist"
          aria-label={t("agent.rewrite.title")}
          className="inline-flex self-start rounded-md border border-border bg-muted/40 p-0.5"
        >
          {VIEWS.map((option) => (
            <button
              key={option}
              type="button"
              role="tab"
              aria-selected={view === option}
              onClick={() => setView(option)}
              className={cn(
                "rounded px-2 py-0.5 text-[11px] font-medium transition-colors",
                view === option
                  ? "bg-background text-foreground shadow-sm"
                  : "text-muted-foreground hover:text-foreground",
              )}
            >
              {t(`agent.rewrite.${option}`)}
            </button>
          ))}
        </div>

        <pre
          role="tabpanel"
          className={cn(
            "max-h-72 overflow-auto whitespace-pre-wrap break-words rounded-lg p-2 font-mono text-[11px] leading-relaxed",
            view === "before"
              ? "bg-destructive/5 text-muted-foreground"
              : view === "after"
                ? "bg-emerald-500/5 text-foreground"
                : "bg-muted/40 text-foreground",
          )}
        >
          {view === "before"
            ? original
            : view === "after"
              ? rewritten
              : ops.map((op, index) =>
                  op.kind === "added" ? (
                    <ins
                      key={index}
                      className="rounded-sm bg-emerald-500/15 text-emerald-800 no-underline dark:text-emerald-300"
                    >
                      {op.text}
                    </ins>
                  ) : op.kind === "removed" ? (
                    <del
                      key={index}
                      className="rounded-sm bg-destructive/10 text-destructive/80 decoration-destructive/50"
                    >
                      {op.text}
                    </del>
                  ) : (
                    <span key={index}>{op.text}</span>
                  ),
                )}
        </pre>

        {missingIds.length ? (
          <p className="flex items-start gap-1.5 text-amber-700 dark:text-amber-400">
            <AlertTriangle className="mt-0.5 size-3 shrink-0" aria-hidden />
            {t("agent.rewrite.missingIds", { ids: missingIds.join(", ") })}
          </p>
        ) : null}
      </div>

      <div className="flex items-center justify-end gap-2 border-t border-border/70 px-3 py-2">
        {state === "missing" ? (
          <span className="mr-auto text-muted-foreground">{t("agent.rewrite.notFound")}</span>
        ) : null}
        {state === "applied" ? (
          <span className="inline-flex items-center gap-1 font-medium text-emerald-700 dark:text-emerald-400">
            <Check className="size-3.5" aria-hidden />
            {t("agent.rewrite.applied")}
          </span>
        ) : (
          <button
            type="button"
            onClick={apply}
            disabled={state !== "ready"}
            className={cn(
              "inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 font-medium shadow-sm transition-colors",
              "disabled:cursor-not-allowed disabled:opacity-40",
              missingIds.length
                ? "bg-amber-600 text-white hover:bg-amber-600/90"
                : "bg-primary text-primary-foreground hover:bg-primary/90",
            )}
          >
            {missingIds.length ? t("agent.rewrite.applyAnyway") : t("agent.rewrite.apply")}
          </button>
        )}
      </div>
    </div>
  );
}

const DIAGRAM_POLL_MS = 3_000;
/** How long a diagram job still running after the tool's own wait is followed. */
const DIAGRAM_FOLLOW_MS = 5 * 60_000;

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

function textField(value: unknown, key: string): string | undefined {
  const field =
    value && typeof value === "object" ? (value as Record<string, unknown>)[key] : undefined;
  return typeof field === "string" ? field : undefined;
}

/**
 * Reloads the Design Models panel when a `generate_diagram` call finishes in
 * this session. Calls replayed from chat history are skipped; a job still
 * running when the tool stopped waiting is followed here until it ends.
 */
export function DiagramResultWatcher({ state, output }: { state: ToolState; output: unknown }) {
  const { refreshDiagrams } = useSrsSync();
  const liveRef = useRef(state !== "output-available" && state !== "output-error");

  const done = state === "output-available";
  const status = textField(output, "status");
  const diagramId = textField(output, "diagram_id");
  const taskId = textField(output, "task_id");
  const reportId = textField(output, "report_id");

  useEffect(() => {
    if (!liveRef.current || !done) return;
    if (status === "completed") {
      if (diagramId) refreshDiagrams(diagramId);
      return;
    }
    if (status !== "processing" || !taskId || !reportId) return;

    let cancelled = false;
    void (async () => {
      const deadline = Date.now() + DIAGRAM_FOLLOW_MS;
      while (!cancelled && Date.now() < deadline) {
        await sleep(DIAGRAM_POLL_MS);
        if (cancelled) return;
        try {
          const task = await diagramTaskStatus(reportId, taskId);
          if (cancelled || task.status === "failed") return;
          if (task.status === "completed") {
            refreshDiagrams(task.result?.diagram_id);
            return;
          }
        } catch {
          /* transient; keep following until the deadline */
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [done, status, diagramId, taskId, reportId, refreshDiagrams]);

  return null;
}
