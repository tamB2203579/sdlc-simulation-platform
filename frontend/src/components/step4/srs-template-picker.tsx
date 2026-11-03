"use client";

/**
 * First-run card of the SRS pane.
 *
 * Nothing is compiled until the user picks a standard and presses Start — the
 * expensive part of the report workspace is an LLM pipeline, so it must be an explicit action
 * rather than a side effect of opening the page. The same card is reused for a
 * deliberate "regenerate with another standard", with an extra warning because
 * that creates a new report id.
 */

import { useState } from "react";
import { Check, FileText, Loader2, Sparkles } from "lucide-react";

import type { ReportStandard } from "@/api/report";
import type { SrsTemplatePickerProps } from "@/components/step4/types";
import { SRS_STANDARDS } from "@/lib/report/use-srs-report";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

export function SrsTemplatePicker({
  mode = "create",
  initialStandard = "nasa",
  pending = false,
  error,
  onStart,
  onClearError,
}: SrsTemplatePickerProps) {
  const { t } = useT();
  const [standard, setStandard] = useState<ReportStandard>(initialStandard);

  const [seenInitial, setSeenInitial] = useState(initialStandard);
  if (initialStandard !== seenInitial) {
    setSeenInitial(initialStandard);
    setStandard(initialStandard);
  }

  const errorText =
    error === "meeting-not-finished"
      ? t("step4.report.setup.meetingNotFinished")
      : error;

  return (
    <div className="flex h-full items-center justify-center overflow-y-auto p-4">
      <div className="w-full max-w-lg space-y-5">
        <div className="space-y-1.5 text-center">
          <span className="mx-auto flex size-11 items-center justify-center rounded-full border border-border bg-background text-primary">
            <FileText className="size-5" aria-hidden />
          </span>
          <h3 className="font-heading text-base font-semibold">
            {mode === "regenerate"
              ? t("step4.report.setup.regenerateTitle")
              : t("step4.report.setup.title")}
          </h3>
          <p className="text-xs leading-relaxed text-muted-foreground">
            {mode === "regenerate"
              ? t("step4.report.setup.regenerateDescription")
              : t("step4.report.setup.description")}
          </p>
        </div>

        <div
          role="radiogroup"
          aria-label={t("step4.report.setup.standardLabel")}
          className="space-y-2"
        >
          {SRS_STANDARDS.map((id) => {
            const active = standard === id;
            return (
              <button
                key={id}
                type="button"
                role="radio"
                aria-checked={active}
                onClick={() => {
                  setStandard(id);
                  onClearError?.();
                }}
                className={cn(
                  "flex w-full items-start gap-3 rounded-xl border px-3.5 py-3 text-left transition-colors",
                  active
                    ? "border-primary/50 bg-primary/5 ring-1 ring-primary/20"
                    : "border-border/70 bg-background hover:bg-muted/40",
                )}
              >
                <span
                  className={cn(
                    "mt-0.5 flex size-4 shrink-0 items-center justify-center rounded-full border",
                    active ? "border-primary bg-primary text-primary-foreground" : "border-border",
                  )}
                  aria-hidden
                >
                  {active ? <Check className="size-3" /> : null}
                </span>

                <span className="min-w-0 flex-1 space-y-0.5">
                  <span className="block font-heading text-sm font-semibold uppercase tracking-wide">
                    {t(`step4.report.setup.standards.${id}.name`)}
                  </span>
                  <span className="block text-xs leading-relaxed text-muted-foreground">
                    {t(`step4.report.setup.standards.${id}.description`)}
                  </span>
                </span>
              </button>
            );
          })}
        </div>

        <div className="space-y-2">
          <button
            type="button"
            disabled={pending}
            onClick={() => onStart(standard)}
            className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-primary px-4 py-2.5 text-sm font-semibold text-primary-foreground transition-colors hover:bg-primary/90 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {pending ? (
              <Loader2 className="size-4 animate-spin" aria-hidden />
            ) : mode === "regenerate" ? null : (
              <Sparkles className="size-4" aria-hidden />
            )}
            {pending
              ? t("step4.report.setup.starting")
              : mode === "regenerate"
                ? t("step4.report.setup.regenerate")
                : t("step4.report.setup.start")}
          </button>

          {mode !== "regenerate" ? (
            <p className="text-center text-[11px] text-muted-foreground">
              {t("step4.report.setup.hint")}
            </p>
          ) : null}

          {errorText ? (
            <p
              role="alert"
              className="rounded-lg border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs text-destructive"
            >
              {errorText}
            </p>
          ) : null}
        </div>
      </div>
    </div>
  );
}
