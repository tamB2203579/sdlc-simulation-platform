"use client";

/**
 * Right pane — the placeholder for the future SRS editor.
 *
 * Deliberately has no logic: the frame, header and disabled actions are here so
 * the three-pane layout is real and the editor can replace the body later
 * without touching the workspace shell. Styled with the same card recipe as
 * every other panel in Steps 1–3 so the three panes read as one surface.
 */

import { FileText, Lock } from "lucide-react";

import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

export function ReportPane({ className }: { className?: string }) {
  const { t } = useT();

  return (
    <section
      className={cn(
        "min-h-0 flex-col overflow-hidden rounded-xl bg-card ring-1 ring-foreground/10",
        className,
      )}
    >
      <header className="flex shrink-0 items-center justify-between gap-3 border-b border-border/70 px-5 py-4">
        <div className="flex min-w-0 items-center gap-2.5">
          <span className="flex size-7 shrink-0 items-center justify-center rounded-lg border border-border bg-background text-muted-foreground">
            <FileText className="size-3.5" aria-hidden />
          </span>
          <div className="min-w-0">
            <h2 className="truncate font-heading text-sm font-semibold leading-tight">
              {t("step4.report.title")}
            </h2>
            <p className="truncate font-mono text-[11px] tracking-wide text-muted-foreground">
              {t("step4.report.subtitle")}
            </p>
          </div>
        </div>

        <div className="flex shrink-0 items-center gap-2">
          <span className="rounded-full border border-border bg-muted/60 px-2 py-0.5 font-mono text-[10px] font-semibold tracking-wide text-muted-foreground uppercase">
            {t("step4.report.comingSoon")}
          </span>
          <button
            type="button"
            disabled
            className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-border bg-background px-2.5 text-xs font-medium text-foreground/70 disabled:cursor-not-allowed disabled:opacity-50"
            title={t("step4.report.comingSoon")}
          >
            <Lock className="size-3" aria-hidden />
            {t("step4.report.export")}
          </button>
        </div>
      </header>

      <div className="min-h-0 flex-1 p-4">
        <div className="flex h-full flex-col items-center justify-center gap-3 rounded-xl border border-dashed border-border/80 bg-muted/20 px-6 text-center">
          <span className="flex size-11 items-center justify-center rounded-full border border-border bg-background text-muted-foreground">
            <FileText className="size-5" aria-hidden />
          </span>
          <div className="space-y-1">
            <p className="font-heading text-sm font-semibold">
              {t("step4.report.placeholder")}
            </p>
            <p className="max-w-xs text-xs leading-relaxed text-muted-foreground">
              {t("step4.report.placeholderHint")}
            </p>
          </div>
        </div>
      </div>
    </section>
  );
}
