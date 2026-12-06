"use client";

/** Review header: progress, verification, submit and Baseline & Lock (offered only when the backend would accept it). */

import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { ChevronDown, Loader2, Lock, ShieldCheck, Send, Sparkles, TriangleAlert } from "lucide-react";
import { toast } from "sonner";

import {
  approveReport,
  getVerification,
  startVerification,
  submitReview,
  verificationStatus,
  type ReviewState,
  type Verification,
} from "@/api/report";
import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import { useT } from "@/lib/i18n";
import { valueLabel } from "@/lib/i18n-core";
import { cn } from "@/lib/utils";

const POLL_MS = 1500;

interface ReviewTopbarActionsProps {
  reportId: string;
  version: number;
  reviews: ReviewState;
  verification: Verification | null;
  locked: boolean;
  onReviews: (state: ReviewState) => void;
  onVerification: (result: Verification | null) => void;
  /** Called with the backend error when an action failed (409s reload the document). */
  onError: (error: unknown) => void;
  /** Jump to a requirement from the verification error list. */
  onOpenFinding: (reqId: string) => void;
  /** Send every requirement with errors to the report agent. */
  onFixAll?: () => void;
}

export function ReviewTopbarActions({
  reportId,
  version,
  reviews,
  verification,
  locked,
  onReviews,
  onVerification,
  onError,
  onOpenFinding,
  onFixAll,
}: ReviewTopbarActionsProps) {
  const { t, message } = useT();
  const [verifying, setVerifying] = useState(false);
  const [pending, setPending] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [findingsOpen, setFindingsOpen] = useState(false);
  const pollRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => () => {
    if (pollRef.current) clearTimeout(pollRef.current);
  }, []);

  const approved = reviews.counts.approved ?? 0;
  const verified = verification?.version === version;
  const errorCount = verified ? Number(verification?.metrics.error_count ?? 0) : 0;
  const warningCount = verified ? Number(verification?.metrics.warning_count ?? 0) : 0;
  const pairCheck = verified ? verification?.pair_check : undefined;
  const canBaseline =
    !locked && reviews.total > 0 && approved === reviews.total && verified && errorCount === 0;

  const runVerification = async () => {
    setVerifying(true);
    try {
      const { task_id } = await startVerification(reportId);
      const poll = async () => {
        try {
          const task = await verificationStatus(reportId, task_id);
          if (task.status === "completed") {
            const result = await getVerification(reportId);
            onVerification(result);
            if (result) {
              const description = result.pair_check ? t("step5.verify.pairCoverage", result.pair_check) : undefined;
              const summary = t("step5.verify.finished", {
                errors: result.metrics.error_count ?? 0,
                warnings: result.metrics.warning_count ?? 0,
              });
              if (result.pair_check?.status === "partial") toast.warning(summary, { description });
              else toast.info(summary, { description });
            } else {
              toast.info(t("step5.verify.noCurrentResult"));
            }
            setVerifying(false);
          } else if (task.status === "failed") {
            if (task.error) console.error("Verification failed", task.error);
            toast.error(t("step5.verify.failed"));
            setVerifying(false);
          } else {
            pollRef.current = setTimeout(poll, POLL_MS);
          }
        } catch (error) {
          setVerifying(false);
          onError(error);
        }
      };
      void poll();
    } catch (error) {
      setVerifying(false);
      onError(error);
    }
  };

  const run = async (action: () => Promise<ReviewState>, success?: string) => {
    setPending(true);
    try {
      onReviews(await action());
      if (success) toast.success(success);
      return true;
    } catch (error) {
      onError(error);
      return false;
    } finally {
      setPending(false);
    }
  };

  const verifyLabel = !verification
    ? t("step5.verify.none")
    : !verified
      ? t("step5.verify.stale", { version: verification.version })
      : errorCount > 0
        ? t("step5.verify.errors", { count: errorCount })
        : warningCount > 0
          ? t("step5.verify.warnings", { count: warningCount })
          : t("step5.verify.clean");

  return (
    <section aria-label={t("step5.progressAria")} className="relative z-20 flex shrink-0 flex-col gap-3 rounded-xl border border-border/80 bg-card px-4 py-3 shadow-xs lg:flex-row lg:items-center lg:gap-5">
      <div className="border-b border-border/70 pb-2 sm:hidden">
        <p className="font-mono text-[10px] font-semibold tracking-widest text-primary">{t("step5.phaseLabel")}</p>
        <h1 className="font-heading text-sm font-semibold">{t("step5.title")}</h1>
      </div>
      <div className="min-w-0 lg:w-60 lg:shrink-0">
        <div className="mb-2 flex items-center justify-between gap-2">
          <p className="text-xs font-semibold">
            {t("step5.progress", { approved, total: reviews.total })}
          </p>
          <span className="rounded-md bg-muted px-1.5 py-0.5 font-mono text-[11px] text-muted-foreground">v{version}</span>
        </div>
        <Progress value={reviews.total ? (approved / reviews.total) * 100 : 0} aria-label={t("step5.progressAria")} />
      </div>

      <div className="flex min-w-0 flex-wrap items-center gap-2 lg:ml-auto lg:justify-end">
        {verified && verification && (verification.findings.length > 0 || pairCheck) ? (
          <div className="relative">
            <button
              type="button"
              aria-expanded={findingsOpen}
              aria-label={verifyLabel}
              title={verifyLabel}
              onClick={() => setFindingsOpen((open) => !open)}
              className={cn(
                "inline-flex items-center gap-1 rounded-md border px-2 py-1 font-mono text-[10px] font-medium transition-colors hover:bg-muted",
                errorCount > 0 ? "border-destructive/30 text-destructive" : "border-border text-muted-foreground",
              )}
            >
              {errorCount > 0 || warningCount > 0
                ? <TriangleAlert className="size-3" aria-hidden />
                : <ShieldCheck className="size-3" aria-hidden />}
              <span>{verifyLabel}</span>
              <ChevronDown className={cn("size-3 transition-transform", findingsOpen && "rotate-180")} aria-hidden />
            </button>
            {findingsOpen ? (
              <>
                <div className="fixed inset-0 z-40" aria-hidden onClick={() => setFindingsOpen(false)} />
                <div className="absolute top-full left-0 z-50 mt-2 w-[min(24rem,calc(100vw-3.5rem))] overflow-hidden rounded-xl border border-border bg-card shadow-xl ring-1 ring-foreground/10 lg:right-0 lg:left-auto">
                  <p className="border-b border-border/70 px-3 py-2 text-[10px] font-semibold uppercase tracking-widest text-muted-foreground">
                    {t("step5.verify.listTitle")}
                  </p>
                  {pairCheck && (
                    <div className="border-b border-border/70 px-3 py-2 text-xs text-muted-foreground">
                      {pairCheck.status === "partial" && <p className="font-medium">{t("step5.verify.partial")}</p>}
                      <p>{t("step5.verify.pairCoverage", pairCheck)}</p>
                    </div>
                  )}
                  <ul className="max-h-[min(20rem,40dvh)] overflow-y-auto p-1">
                    {verification.findings
                      .map((finding, index) => (
                        <li key={`${finding.req_id}-${finding.code}-${index}`}>
                          <button
                            type="button"
                            disabled={!finding.req_id}
                            onClick={() => {
                              setFindingsOpen(false);
                              if (finding.req_id) onOpenFinding(finding.req_id);
                            }}
                            className="flex w-full flex-col gap-0.5 rounded-lg px-2.5 py-2 text-left transition-colors hover:bg-muted/70 disabled:cursor-default"
                          >
                            <span className="flex items-center gap-2">
                              <span className="font-mono text-[11px] font-semibold text-primary">
                                {finding.req_id ?? t("step5.verify.document")}
                                {finding.related_req_id ? ` ↔ ${finding.related_req_id}` : ""}
                              </span>
                              <span className={cn(
                                "rounded px-1 font-mono text-[9px] uppercase",
                                finding.severity === "error" ? "bg-destructive/10 text-destructive" : "bg-muted text-muted-foreground",
                              )}>
                                {valueLabel(finding.code, t)}
                              </span>
                            </span>
                            <span className="text-xs text-foreground/80">{message(finding.message)}</span>
                          </button>
                        </li>
                      ))}
                  </ul>
                  {errorCount > 0 && onFixAll && !locked ? (
                    <div className="border-t border-border/70 p-2">
                      <Button
                        size="sm"
                        className="w-full"
                        onClick={() => {
                          setFindingsOpen(false);
                          onFixAll();
                        }}
                      >
                        <Sparkles aria-hidden />
                        {t("step5.verify.fixAll")}
                      </Button>
                    </div>
                  ) : null}
                </div>
              </>
            ) : null}
          </div>
        ) : (
          <span
            className={cn(
              "rounded-md bg-muted px-2 py-1 font-mono text-[10px]",
              verified && pairCheck?.status !== "partial" ? "text-chart-3" : "text-muted-foreground",
            )}
          >
            {verifyLabel}
          </span>
        )}

        {locked ? (
          <span className="inline-flex items-center gap-1.5 rounded-md border border-chart-3/40 bg-chart-3/10 px-2 py-1 font-mono text-[11px] font-semibold text-chart-3">
            <Lock className="size-3.5" aria-hidden />
            {t("step5.baseline.locked", { version: reviews.approved_version ?? version })}
          </span>
        ) : (
          <>
            <Button size="sm" variant="outline" disabled={verifying} onClick={() => void runVerification()}>
              {verifying ? <Loader2 className="animate-spin" aria-hidden /> : <ShieldCheck aria-hidden />}
              {t("step5.verify.run")}
            </Button>
            {reviews.review_status === "draft" ? (
              <Button size="sm" variant="outline" disabled={pending} onClick={() => void run(() => submitReview(reportId))}>
                <Send aria-hidden />
                {t("step5.submit")}
              </Button>
            ) : null}
            <Button
              size="sm"
              disabled={!canBaseline || pending}
              title={canBaseline ? undefined : t("step5.baseline.blocked")}
              onClick={() => setConfirming(true)}
            >
              <Lock aria-hidden />
              {t("step5.baseline.action")}
            </Button>
          </>
        )}
      </div>

      {confirming ? createPortal(
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-background/60 p-4 backdrop-blur-sm"
          role="dialog"
          aria-modal="true"
          aria-label={t("step5.baseline.title")}
          onClick={() => setConfirming(false)}
        >
          <div
            className="w-full max-w-md rounded-xl border border-border bg-card p-5 shadow-xl ring-1 ring-foreground/10"
            onClick={(event) => event.stopPropagation()}
          >
            <h2 className="font-heading text-base font-semibold">{t("step5.baseline.title")}</h2>
            <p className="mt-2 text-sm text-muted-foreground">
              {t("step5.baseline.body", { version, total: reviews.total })}
            </p>
            <div className="mt-4 flex justify-end gap-2">
              <Button variant="ghost" onClick={() => setConfirming(false)}>
                {t("step5.cancel")}
              </Button>
              <Button
                disabled={pending}
                onClick={async () => {
                  if (await run(() => approveReport(reportId, version), t("step5.baseline.done", { version }))) {
                    setConfirming(false);
                  }
                }}
              >
                {pending ? <Loader2 className="animate-spin" aria-hidden /> : <Lock aria-hidden />}
                {t("step5.baseline.confirm")}
              </Button>
            </div>
          </div>
        </div>,
        document.body,
      ) : null}
    </section>
  );
}
