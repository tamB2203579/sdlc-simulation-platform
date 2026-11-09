"use client";

/**
 * Version menu for the report topbar, next to Export.
 *
 * Lists every saved version of the SRS (newest first). Picking one loads it
 * into the editor's working copy; saving then makes it the newest version.
 * Picking the current version discards unsaved edits. Nothing is written to
 * the backend from here — only the editor's Save button does that.
 */

import { useEffect, useRef, useState } from "react";
import { Check, ChevronDown, History, Loader2, Lock } from "lucide-react";
import { toast } from "sonner";

import { useSrsSync } from "@/components/step4/srs-sync-context";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

function formatSavedAt(value: string | null, locale: string): string {
  if (!value) return "";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? ""
    : date.toLocaleString(locale, { dateStyle: "short", timeStyle: "short" });
}

export function SrsVersionDropdown() {
  const { t, lang } = useT();
  const { report } = useSrsSync();
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [opening, setOpening] = useState<number | null>(null);
  const ref = useRef<HTMLDivElement>(null);

  const disabled = report.phase !== "completed" || !report.document;
  const shown = report.openedVersion ?? report.version;
  const isShownBaseline = report.versions.some((item) => item.version === shown && item.is_baseline);
  const { refreshVersions, version } = report;
  const locale = lang === "vi" ? "vi-VN" : "en-GB";

  useEffect(() => {
    if (!disabled) void refreshVersions();
  }, [disabled, refreshVersions, version]);

  useEffect(() => {
    if (!open) return;
    function onDown(e: MouseEvent) {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    }
    window.addEventListener("mousedown", onDown);
    return () => window.removeEventListener("mousedown", onDown);
  }, [open]);

  const toggle = () => {
    if (open) {
      setOpen(false);
      return;
    }
    setOpen(true);
    setLoading(true);
    void report.refreshVersions().finally(() => setLoading(false));
  };

  const choose = async (version: number) => {
    if (version === shown && !report.modified) {
      setOpen(false);
      return;
    }
    if (report.modified && !window.confirm(t("step4.report.versions.discardConfirm"))) return;
    setOpening(version);
    const ok = await report.openVersion(version);
    setOpening(null);
    if (ok) setOpen(false);
    else toast.error(t("step4.report.versions.openFailed"));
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
        title={t("step4.report.versions.title")}
      >
        <History className="size-3.5" aria-hidden />
        <span className="font-mono">v{shown}</span>
        {isShownBaseline && (
          <span
            className="inline-flex items-center gap-1 rounded bg-chart-3/10 px-1 text-[10px] font-semibold text-chart-3"
            title={t("step4.report.versions.baseline")}
          >
            <Lock className="size-3" aria-hidden />
            <span>{t("step4.report.versions.baseline")}</span>
          </span>
        )}
        {report.dirty ? (
          <span
            className="size-1.5 rounded-full bg-amber-500"
            aria-label={t("step4.report.editor.dirty")}
          />
        ) : null}
        <ChevronDown className="size-3" aria-hidden />
      </button>

      {open && !disabled && (
        <div
          role="menu"
          className="absolute right-0 top-full z-20 mt-1 w-64 overflow-hidden rounded-lg border border-border bg-card p-1 shadow-lg ring-1 ring-foreground/10"
        >
          <p className="px-2.5 pb-1 pt-1.5 text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">
            {t("step4.report.versions.title")}
          </p>

          {loading && report.versions.length === 0 ? (
            <div className="flex items-center gap-2 px-2.5 py-2 text-xs text-muted-foreground">
              <Loader2 className="size-3.5 animate-spin" aria-hidden />
              {t("step4.report.versions.loading")}
            </div>
          ) : report.versions.length === 0 ? (
            <p className="px-2.5 py-2 text-xs text-muted-foreground">
              {t("step4.report.versions.empty")}
            </p>
          ) : (
            <div className="max-h-72 overflow-y-auto">
              {report.versions.map((item) => {
                const selected = item.version === shown;
                const savedAt = formatSavedAt(item.saved_at, locale);
                return (
                  <button
                    key={item.version}
                    type="button"
                    role="menuitemradio"
                    aria-checked={selected}
                    disabled={opening !== null}
                    onClick={() => void choose(item.version)}
                    className={cn(
                      "flex w-full cursor-pointer items-center gap-2 rounded-md px-2.5 py-1.5 text-left text-xs transition-colors hover:bg-muted disabled:cursor-wait",
                      selected && "bg-muted/70",
                    )}
                  >
                    <span className="w-8 shrink-0 font-mono font-semibold text-foreground">
                      v{item.version}
                    </span>
                    <span className="min-w-0 flex-1">
                      <span className="flex flex-wrap items-center gap-1 font-medium text-foreground">
                        <span>{t(`step4.report.versions.source.${item.source}`)}</span>
                        {item.is_current ? (
                          <span className="rounded bg-primary/10 px-1 py-px text-[10px] font-semibold text-primary">
                            {t("step4.report.versions.current")}
                          </span>
                        ) : null}
                        {item.is_baseline && (
                          <span className="inline-flex items-center gap-1 rounded bg-chart-3/10 px-1 py-px text-[10px] font-semibold text-chart-3">
                            <Lock className="size-3" aria-hidden />
                            {t("step4.report.versions.baseline")}
                          </span>
                        )}
                      </span>
                      {savedAt ? (
                        <span className="block truncate text-[11px] text-muted-foreground">
                          {savedAt}
                        </span>
                      ) : null}
                    </span>
                    {opening === item.version ? (
                      <Loader2 className="size-3.5 shrink-0 animate-spin text-muted-foreground" aria-hidden />
                    ) : selected ? (
                      <Check className="size-3.5 shrink-0 text-primary" aria-hidden />
                    ) : null}
                  </button>
                );
              })}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
