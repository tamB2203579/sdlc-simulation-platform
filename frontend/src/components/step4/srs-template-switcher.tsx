"use client";

/**
 * Template menu for the Step 4 report topbar: one entry per SRS standard.
 *
 * A simulation keeps one report per standard. Picking a compiled one opens it
 * in the editor; picking one that does not exist yet hands off to the compile
 * dialog with that standard preselected, so nothing is compiled by accident.
 */

import { useEffect, useRef, useState } from "react";
import { Check, ChevronDown, FileStack, Loader2, Plus } from "lucide-react";
import { toast } from "sonner";

import type { ReportStandard } from "@/api/report";
import { useSrsSync } from "@/components/step4/srs-sync-context";
import type { SrsTemplateSwitcherProps } from "@/components/step4/types";
import { useT } from "@/lib/i18n";
import { SRS_STANDARDS } from "@/lib/report/use-srs-report";
import { cn } from "@/lib/utils";

function formatUpdatedAt(value: string | undefined, locale: string): string {
  if (!value) return "";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? ""
    : date.toLocaleString(locale, { dateStyle: "short", timeStyle: "short" });
}

export function SrsTemplateSwitcher({ onCompile }: SrsTemplateSwitcherProps) {
  const { t, lang } = useT();
  const { report } = useSrsSync();
  const [open, setOpen] = useState(false);
  const [switching, setSwitching] = useState<ReportStandard | null>(null);
  const ref = useRef<HTMLDivElement>(null);

  const locale = lang === "vi" ? "vi-VN" : "en-GB";
  const disabled = report.phase === "loading" || switching !== null;

  useEffect(() => {
    if (!open) return;
    function onDown(e: MouseEvent) {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    }
    window.addEventListener("mousedown", onDown);
    return () => window.removeEventListener("mousedown", onDown);
  }, [open]);

  const toggle = () => {
    if (!open) void report.refreshReports();
    setOpen((value) => !value);
  };

  const choose = async (standard: ReportStandard) => {
    const exists = report.reports.some((item) => item.standard === standard);
    if (!exists) {
      setOpen(false);
      onCompile(standard);
      return;
    }
    if (standard === report.standard && report.reportId) {
      setOpen(false);
      return;
    }
    if (report.dirty && !window.confirm(t("step4.report.templates.discardConfirm"))) return;
    setSwitching(standard);
    const ok = await report.switchReport(standard);
    setSwitching(null);
    if (ok) setOpen(false);
    else toast.error(t("step4.report.templates.openFailed"));
  };

  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        disabled={disabled}
        onClick={toggle}
        aria-haspopup="menu"
        aria-expanded={open}
        className="inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-lg border border-border bg-background px-2.5 text-xs font-medium text-foreground transition-colors hover:bg-muted disabled:cursor-not-allowed disabled:opacity-50"
        title={t("step4.report.templates.title")}
      >
        {switching ? (
          <Loader2 className="size-3.5 animate-spin" aria-hidden />
        ) : (
          <FileStack className="size-3.5" aria-hidden />
        )}
        <span className="font-mono">{report.standard.toUpperCase()}</span>
        <ChevronDown className="size-3" aria-hidden />
      </button>

      {open && (
        <div
          role="menu"
          className="absolute right-0 top-full z-20 mt-1 w-64 overflow-hidden rounded-lg border border-border bg-card p-1 shadow-lg ring-1 ring-foreground/10"
        >
          <p className="px-2.5 pb-1 pt-1.5 text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">
            {t("step4.report.templates.title")}
          </p>
          {SRS_STANDARDS.map((standard) => {
            const item = report.reports.find((entry) => entry.standard === standard);
            const selected = Boolean(item) && item?.report_id === report.reportId;
            const updatedAt = formatUpdatedAt(item?.updated_at, locale);
            return (
              <button
                key={standard}
                type="button"
                role="menuitemradio"
                aria-checked={selected}
                disabled={switching !== null}
                onClick={() => void choose(standard)}
                className={cn(
                  "flex w-full cursor-pointer items-center gap-2 rounded-md px-2.5 py-1.5 text-left text-xs transition-colors hover:bg-muted disabled:cursor-wait",
                  selected && "bg-muted/70",
                )}
              >
                <span className="min-w-0 flex-1">
                  <span className="block truncate font-medium text-foreground">
                    {t(`step4.report.setup.standards.${standard}.name`)}
                  </span>
                  <span className="block truncate text-[11px] text-muted-foreground">
                    {item
                      ? [
                          `v${item.version}`,
                          t(`step4.report.status.${item.status}`),
                          updatedAt,
                        ]
                          .filter(Boolean)
                          .join(" · ")
                      : t("step4.report.templates.notCompiled")}
                  </span>
                </span>
                {switching === standard ? (
                  <Loader2 className="size-3.5 shrink-0 animate-spin text-muted-foreground" aria-hidden />
                ) : selected ? (
                  <Check className="size-3.5 shrink-0 text-primary" aria-hidden />
                ) : !item ? (
                  <span className="inline-flex shrink-0 items-center gap-0.5 text-[11px] font-medium text-primary">
                    <Plus className="size-3" aria-hidden />
                    {t("step4.report.templates.compile")}
                  </span>
                ) : null}
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}
