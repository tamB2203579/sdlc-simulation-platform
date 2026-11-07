"use client";

/**
 * Bulk review over the checked requirements: select all in the chapter, then
 * approve or reject them in one go. Rejecting asks for one shared reason, like
 * the single-card flow.
 */

import { useState } from "react";
import { Check, Loader2, X } from "lucide-react";

import type { RequirementReviewStatus } from "@/api/report";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { useT } from "@/lib/i18n";

interface ReviewBulkBarProps {
  /** Requirement ids shown in the current chapter. */
  chapterIds: string[];
  selected: ReadonlySet<string>;
  busy: boolean;
  onSelectionChange: (next: Set<string>) => void;
  /** Resolves true when every decision was saved. */
  onDecide: (status: RequirementReviewStatus, comment?: string) => Promise<boolean>;
}

export function ReviewBulkBar({ chapterIds, selected, busy, onSelectionChange, onDecide }: ReviewBulkBarProps) {
  const { t } = useT();
  const [rejecting, setRejecting] = useState(false);
  const [reason, setReason] = useState("");

  const allChecked = chapterIds.length > 0 && chapterIds.every((id) => selected.has(id));
  const toggleAll = () => {
    const next = new Set(selected);
    for (const id of chapterIds) {
      if (allChecked) next.delete(id);
      else next.add(id);
    }
    onSelectionChange(next);
  };

  const count = selected.size;

  return (
    <div className="mb-3 space-y-2 rounded-xl border border-border/80 bg-card px-4 py-2.5 ring-1 ring-foreground/5">
      <div className="flex flex-wrap items-center gap-3">
        <label className="flex cursor-pointer items-center gap-2 text-xs text-muted-foreground">
          <input
            type="checkbox"
            checked={allChecked}
            onChange={toggleAll}
            disabled={busy}
            className="size-4 accent-primary"
          />
          {t("step5.bulk.selectAll")}
        </label>
        <span className="font-mono text-[11px] text-muted-foreground">
          {t("step5.bulk.selected", { count })}
        </span>
        <div className="ml-auto flex flex-wrap gap-2">
          <Button size="sm" disabled={busy || count === 0} onClick={() => void onDecide("approved")}>
            {busy ? <Loader2 className="animate-spin" aria-hidden /> : <Check aria-hidden />}
            {t("step5.bulk.approve", { count })}
          </Button>
          <Button
            size="sm"
            variant="destructive"
            disabled={busy || count === 0}
            aria-pressed={rejecting}
            onClick={() => setRejecting((open) => !open)}
          >
            <X aria-hidden />
            {t("step5.bulk.reject", { count })}
          </Button>
        </div>
      </div>

      {rejecting && count > 0 ? (
        <div className="space-y-2">
          <Textarea
            value={reason}
            onChange={(event) => setReason(event.target.value)}
            placeholder={t("step5.card.rejectReason")}
            aria-label={t("step5.card.rejectReason")}
            className="min-h-16 text-sm"
            autoFocus
          />
          <div className="flex justify-end gap-2">
            <Button size="sm" variant="ghost" onClick={() => setRejecting(false)}>
              {t("step5.cancel")}
            </Button>
            <Button
              size="sm"
              variant="destructive"
              disabled={busy || !reason.trim()}
              onClick={async () => {
                if (await onDecide("rejected", reason.trim())) {
                  setRejecting(false);
                  setReason("");
                }
              }}
            >
              {t("step5.bulk.reject", { count })}
            </Button>
          </div>
        </div>
      ) : null}
    </div>
  );
}
