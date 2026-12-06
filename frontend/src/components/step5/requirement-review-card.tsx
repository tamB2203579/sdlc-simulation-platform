"use client";

/** One requirement under review; requesting a change or rejecting needs a reason, stored as a comment. */

import { useState } from "react";
import { Check, Loader2, PanelRight, PencilLine, Sparkles, TriangleAlert, Users, X } from "lucide-react";

import type {
  ReportRequirement,
  RequirementReview,
  RequirementReviewStatus,
  VerificationFinding,
} from "@/api/report";
import { RefineRequestBox } from "@/components/step5/refine-request-box";
import { ReviewStatusBadge } from "@/components/step5/review-status";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { useT } from "@/lib/i18n";
import { valueLabel } from "@/lib/i18n-core";
import { cn } from "@/lib/utils";

type ReasonMode = Extract<RequirementReviewStatus, "needs_change" | "rejected">;

interface RequirementReviewCardProps {
  requirement: ReportRequirement | undefined;
  review: RequirementReview;
  findings: VerificationFinding[];
  selected: boolean;
  locked: boolean;
  busy: boolean;
  onSelect: () => void;
  onShowDetails: () => void;
  /** Bulk-selection checkbox; hidden when omitted. */
  checked?: boolean;
  onCheckedChange?: (checked: boolean) => void;
  /** True while unsaved AI edits are pending: decisions wait until they are saved or discarded. */
  draft?: boolean;
  /** Open the report agent on this requirement with the reviewer's request (findings are added when there are errors). */
  onRefine?: (request: string) => void;
  /** Ask the stakeholder agents about this requirement. */
  onAsk?: () => void;
  /** Resolves true when the decision was saved. */
  onDecide: (status: RequirementReviewStatus, comment?: string) => Promise<boolean>;
}

export function RequirementReviewCard({
  requirement,
  review,
  findings,
  selected,
  locked,
  busy,
  onSelect,
  onShowDetails,
  checked,
  onCheckedChange,
  draft = false,
  onRefine,
  onAsk,
  onDecide,
}: RequirementReviewCardProps) {
  const { t, message } = useT();
  const hasErrors = findings.some((f) => f.severity === "error");
  const frozen = busy || draft;
  const [mode, setMode] = useState<ReasonMode | null>(null);
  const [reason, setReason] = useState("");
  const [refining, setRefining] = useState(false);

  const submitReason = async () => {
    if (!mode || !reason.trim()) return;
    if (await onDecide(mode, reason.trim())) {
      setMode(null);
      setReason("");
    }
  };

  return (
    <article
      onClick={onSelect}
      className={cn(
        "cursor-pointer rounded-xl border bg-card p-4 ring-1 ring-foreground/5 transition-colors",
        selected ? "border-primary/60 ring-primary/20" : "border-border/80 hover:border-border",
      )}
    >
      <header className="flex flex-wrap items-start gap-3">
        {onCheckedChange ? (
          <input
            type="checkbox"
            checked={Boolean(checked)}
            onChange={(event) => onCheckedChange(event.target.checked)}
            onClick={(event) => event.stopPropagation()}
            aria-label={t("step5.bulk.selectOne", { id: review.req_id })}
            className="mt-0.5 size-4 shrink-0 cursor-pointer accent-primary"
          />
        ) : null}
        <div className="min-w-0 flex-1">
          <p className="font-mono text-[11px] font-semibold text-primary">{review.req_id}</p>
          {requirement?.title ? (
            <h3 className="mt-0.5 font-heading text-sm font-semibold">{requirement.title}</h3>
          ) : null}
        </div>
        {requirement?.priority ? (
          <span className="shrink-0 rounded-md border border-border px-1.5 py-0.5 text-[10px] uppercase text-muted-foreground">
            {valueLabel(requirement.priority, t)}
          </span>
        ) : null}
        <ReviewStatusBadge status={review.status} />
      </header>

      <p className="mt-2 text-sm leading-relaxed text-foreground/85">
        {review.statement ?? requirement?.statement}
      </p>

      {findings.length > 0 ? (
        <ul className="mt-2 space-y-1">
          {findings.map((finding, index) => (
            <li
              key={`${finding.code}-${index}`}
              className={cn(
                "flex items-start gap-1.5 text-xs",
                finding.severity === "error" ? "text-destructive" : "text-amber-600 dark:text-amber-400",
              )}
            >
              <TriangleAlert className="mt-0.5 size-3 shrink-0" aria-hidden />
              {message(finding.message)}
            </li>
          ))}
        </ul>
      ) : null}

      {review.comments.length > 0 ? (
        <p className="mt-2 text-[10px] text-muted-foreground">
          {t("step5.card.comments", { count: review.comments.length })}
        </p>
      ) : null}

      <div className="mt-3 space-y-2" onClick={(event) => event.stopPropagation()}>
        <div className="flex flex-wrap items-center gap-2">
          {locked ? null : (
            <>
            <Button
              size="sm"
              disabled={frozen || review.status === "approved"}
              onClick={() => {
                setMode(null);
                void onDecide("approved");
              }}
            >
              {busy ? <Loader2 className="animate-spin" aria-hidden /> : <Check aria-hidden />}
              {t("step5.card.approve")}
            </Button>
            <Button
              size="sm"
              variant="outline"
              disabled={frozen}
              aria-pressed={mode === "needs_change"}
              onClick={() => {
                setRefining(false);
                setMode(mode === "needs_change" ? null : "needs_change");
              }}
            >
              <PencilLine aria-hidden />
              {t("step5.card.requestChange")}
            </Button>
            <Button
              size="sm"
              variant="destructive"
              disabled={frozen}
              aria-pressed={mode === "rejected"}
              onClick={() => {
                setRefining(false);
                setMode(mode === "rejected" ? null : "rejected");
              }}
            >
              <X aria-hidden />
              {t("step5.card.reject")}
            </Button>
            </>
          )}
          <div className="ml-auto flex flex-wrap gap-1.5">
            <Button size="sm" variant="ghost" onClick={onShowDetails} className="xl:hidden">
              <PanelRight aria-hidden />
              {t("step5.panes.details")}
            </Button>
            {onAsk ? (
              <Button size="sm" variant="ghost" onClick={onAsk} className="text-muted-foreground">
                <Users aria-hidden />
                {t("step5.card.ask")}
              </Button>
            ) : null}
            {onRefine && !locked ? (
              <Button
                size="sm"
                variant={hasErrors ? "outline" : "ghost"}
                aria-expanded={refining}
                onClick={() => {
                  setMode(null);
                  setRefining((open) => !open);
                }}
                className={hasErrors ? "border-primary/40 text-primary hover:bg-primary/5" : "text-muted-foreground"}
              >
                <Sparkles aria-hidden />
                {t(hasErrors ? "step5.card.fixWithAgent" : "step5.card.refine")}
              </Button>
            ) : null}
          </div>
        </div>

          {refining && onRefine && !locked ? (
            <RefineRequestBox
              errorCount={findings.filter((f) => f.severity === "error").length}
              onCancel={() => setRefining(false)}
              onSubmit={(request) => {
                setRefining(false);
                onRefine(request);
              }}
            />
          ) : null}

          {mode && !locked ? (
            <div className="space-y-2">
              <Textarea
                value={reason}
                onChange={(event) => setReason(event.target.value)}
                placeholder={t(
                  mode === "rejected" ? "step5.card.rejectReason" : "step5.card.changeReason",
                )}
                aria-label={t(
                  mode === "rejected" ? "step5.card.rejectReason" : "step5.card.changeReason",
                )}
                className="min-h-20 text-sm"
                autoFocus
              />
              <div className="flex justify-end gap-2">
                <Button size="sm" variant="ghost" onClick={() => setMode(null)}>
                  {t("step5.cancel")}
                </Button>
                <Button
                  size="sm"
                  variant={mode === "rejected" ? "destructive" : "default"}
                  disabled={frozen || !reason.trim()}
                  onClick={() => void submitReason()}
                >
                  {t(mode === "rejected" ? "step5.card.confirmReject" : "step5.card.confirmChange")}
                </Button>
              </div>
            </div>
          ) : null}
      </div>
    </article>
  );
}
