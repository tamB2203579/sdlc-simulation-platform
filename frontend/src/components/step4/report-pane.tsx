"use client";

/**
 * Right pane — the SRS document.
 *
 * Four states, all driven by the shared report hook:
 *   loading   → spinner;
 *   idle      → template picker + "Start SRS synthesis" (nothing is compiled
 *               until the user asks for it);
 *   generating/completed → outline tree + editor/preview;
 *   failed    → the error with a retry.
 *
 * The diagram canvas and the export menu keep their own tab; both target the
 * resolved report id and stay disabled until one exists.
 */

import { useMemo, useState } from "react";
import {
  FileText,
  ListTree,
  Loader2,
  RefreshCw,
  TriangleAlert,
  Workflow,
  X,
  type LucideIcon,
} from "lucide-react";

import { DesignModelsPanel } from "@/components/step4/design-models-panel";
import { ExportArtifactsDropdown } from "@/components/step4/export-artifacts-dropdown";
import { SrsMarkdownEditor } from "@/components/step4/srs-markdown-editor";
import { SrsOutlineTree } from "@/components/step4/srs-outline-tree";
import { SrsTemplatePicker } from "@/components/step4/srs-template-picker";
import { SrsTemplateSwitcher } from "@/components/step4/srs-template-switcher";
import { SrsVersionDropdown } from "@/components/step4/srs-version-dropdown";
import { useSrsSync } from "@/components/step4/srs-sync-context";
import type { ReportPaneProps, ReportView } from "@/components/step4/types";
import type { ReportStandard } from "@/api/report";
import { useT } from "@/lib/i18n";
import { useProgressiveText } from "@/lib/report/use-progressive-text";
import { cn } from "@/lib/utils";

const VIEWS: { id: ReportView; Icon: LucideIcon }[] = [
  { id: "srs", Icon: FileText },
  { id: "diagram", Icon: Workflow },
];

export function ReportPane({ className, inert }: ReportPaneProps) {
  const { t } = useT();
  const { report, openSection, sectionRequest } = useSrsSync();

  const [view, setView] = useState<ReportView>("srs");
  const [outlineOpen, setOutlineOpen] = useState(true);
  const [pickerOpen, setPickerOpen] = useState(false);
  /** Standard preselected in the compile dialog (from the template menu). */
  const [pickerStandard, setPickerStandard] = useState<ReportStandard | null>(null);
  const [activeAnchor, setActiveAnchor] = useState<string | null>(null);

  // Keep the clicked chapter marked even though the cross-pane request itself
  // is consumed by the editor.
  const [seenSectionRequest, setSeenSectionRequest] = useState<typeof sectionRequest>(null);
  if (sectionRequest !== seenSectionRequest) {
    setSeenSectionRequest(sectionRequest);
    if (sectionRequest) setActiveAnchor(sectionRequest.anchor);
  }

  const ViewIcon = VIEWS.find(({ id }) => id === view)?.Icon ?? FileText;
  const showEditor = report.phase === "generating" || report.phase === "completed";

  // Chapters arrive whole from the compiler; reveal them gradually instead.
  const streamed = useProgressiveText(report.markdown, report.phase === "generating");
  const streaming = report.phase === "generating" || streamed.revealing;
  // The outline lists only chapters whose heading has already been revealed.
  const outlineSections = useMemo(
    () =>
      streaming
        ? report.sections.filter((section) => streamed.text.includes(`\n## ${section.title}`))
        : report.sections,
    [report.sections, streamed.text, streaming],
  );

  // A cross-pane jump needs the SRS tab visible.
  const [seenPhase, setSeenPhase] = useState(report.phase);
  if (report.phase !== seenPhase) {
    setSeenPhase(report.phase);
    if (report.phase === "completed" || report.phase === "generating") setView("srs");
  }

  // The dialog stays open until the compile has started, so its error shows there.
  const handleStart = async (standard: ReportStandard) => {
    if (report.dirty && !window.confirm(t("step4.report.setup.discardUnsaved"))) return;
    if (await report.startSynthesis(standard)) setPickerOpen(false);
  };

  const openPicker = (standard?: ReportStandard) => {
    report.clearStartError();
    setPickerStandard(standard ?? null);
    setPickerOpen(true);
  };

  return (
    <section
      className={cn(
        "min-h-0 flex-col overflow-hidden rounded-xl bg-card ring-1 ring-foreground/10",
        className,
      )}
      inert={inert}
    >
      <header className="flex shrink-0 items-center justify-between gap-3 border-b border-border/70 px-4 py-3">
        <div className="flex min-w-0 items-center gap-2.5">
          <span className="flex size-7 shrink-0 items-center justify-center rounded-lg border border-border bg-background text-muted-foreground">
            <ViewIcon className="size-3.5" aria-hidden />
          </span>
          <div className="min-w-0">
            <h2 className="truncate font-heading text-sm font-semibold leading-tight">
              {t("step4.report.title")}
            </h2>
            <p
              className="truncate font-mono text-[11px] tracking-wide text-muted-foreground"
              title={report.phase === "generating" ? (report.currentStage ?? undefined) : undefined}
            >
              {report.phase === "completed" && report.document
                ? `${report.standard.toUpperCase()} · v${report.version}`
                : report.phase === "generating"
                  ? `${t("step4.report.status.generating")} · ${report.standard.toUpperCase()} · ${report.progress}%`
                  : t(`step4.report.status.${report.phase}`)}
            </p>
          </div>
        </div>

        <div className="flex shrink-0 items-center gap-1.5">
          {showEditor ? (
            <button
              type="button"
              onClick={() => setOutlineOpen((open) => !open)}
              aria-pressed={outlineOpen}
              aria-label={t("step4.report.outline.title")}
              title={t("step4.report.outline.title")}
              className={cn(
                "hidden size-8 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-muted hover:text-foreground md:inline-flex",
                outlineOpen && "bg-muted/70 text-foreground",
              )}
            >
              <ListTree className="size-4" aria-hidden />
            </button>
          ) : null}

          {showEditor ? (
            <button
              type="button"
              onClick={() => openPicker()}
              disabled={report.phase === "generating"}
              aria-label={t("step4.report.setup.regenerate")}
              title={t("step4.report.setup.regenerate")}
              className="inline-flex size-8 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-muted hover:text-foreground disabled:opacity-40"
            >
              <RefreshCw className="size-3.5" aria-hidden />
            </button>
          ) : null}

          <div
            role="tablist"
            aria-label={t("step4.report.viewAria")}
            className="flex items-center gap-0.5 rounded-lg border border-border bg-muted/60 p-0.5"
          >
            {VIEWS.map(({ id, Icon }) => {
              const active = view === id;
              const label = t(`step4.report.views.${id}`);
              return (
                <button
                  key={id}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  aria-label={label}
                  title={label}
                  onClick={() => setView(id)}
                  className={cn(
                    "inline-flex size-7 cursor-pointer items-center justify-center rounded-md transition-all duration-200 active:scale-95",
                    active
                      ? "bg-card text-foreground shadow-sm ring-1 ring-foreground/10"
                      : "text-muted-foreground hover:bg-card/50 hover:text-foreground",
                  )}
                >
                  <Icon className="size-3.5" aria-hidden />
                </button>
              );
            })}
          </div>
          {showEditor || report.reports.length > 0 ? (
            <SrsTemplateSwitcher onCompile={openPicker} />
          ) : null}
          {showEditor ? <SrsVersionDropdown /> : null}
          <ExportArtifactsDropdown
            reportId={report.reportId}
            version={report.openedVersion ?? undefined}
            historical={report.openedVersion !== null}
          />
        </div>
      </header>

      <div className="min-h-0 flex-1">
        {report.phase === "loading" ? (
          <div className="flex h-full items-center justify-center gap-2 text-xs text-muted-foreground">
            <Loader2 className="size-4 animate-spin" aria-hidden />
            {t("step4.report.setup.loading")}
          </div>
        ) : report.phase === "idle" ? (
          <SrsTemplatePicker
            onStart={(standard) => void handleStart(standard)}
            pending={report.startPending}
            error={report.startError}
            onClearError={report.clearStartError}
          />
        ) : report.phase === "failed" ? (
          <div className="flex h-full flex-col items-center justify-center gap-3 px-6 text-center">
            <span className="flex size-11 items-center justify-center rounded-full border border-destructive/30 bg-destructive/10 text-destructive">
              <TriangleAlert className="size-5" aria-hidden />
            </span>
            <div className="space-y-1">
              <p className="font-heading text-sm font-semibold">
                {t("step4.report.status.failed")}
              </p>
              <p className="max-w-xs text-xs leading-relaxed text-muted-foreground">
                {report.error ?? t("step4.report.setup.loadError")}
              </p>
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={report.reload}
                className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-background px-3 py-1.5 text-xs font-medium hover:bg-muted"
              >
                <RefreshCw className="size-3.5" aria-hidden />
                {t("step4.report.setup.retry")}
              </button>
              <button
                type="button"
                onClick={() => openPicker()}
                className="inline-flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90"
              >
                {t("step4.report.setup.regenerate")}
              </button>
            </div>
          </div>
        ) : view === "diagram" ? (
          <div className="h-full p-4">
            <DesignModelsPanel reportId={report.reportId} className="h-full" />
          </div>
        ) : (
          <div className="flex h-full min-h-0">
            <div className="min-w-0 flex-1">
              <SrsMarkdownEditor
                sections={report.sections}
                streamText={streamed.text}
                streaming={streaming}
              />
            </div>
            {outlineOpen ? (
              <SrsOutlineTree
                sections={outlineSections}
                activeAnchor={activeAnchor}
                generating={streaming}
                onSelect={(anchor) => {
                  setActiveAnchor(anchor);
                  openSection(anchor);
                }}
                className="hidden w-52 shrink-0 border-l border-border/70 md:block"
              />
            ) : null}
          </div>
        )}
      </div>

      {pickerOpen ? (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-background/70 p-6 backdrop-blur-sm"
          role="dialog"
          aria-modal="true"
          aria-label={t("step4.report.setup.regenerateTitle")}
          onClick={() => setPickerOpen(false)}
        >
          <div
            className="relative w-full max-w-lg overflow-hidden rounded-2xl border border-border bg-card shadow-xl ring-1 ring-foreground/10"
            onClick={(event) => event.stopPropagation()}
          >
            <button
              type="button"
              onClick={() => setPickerOpen(false)}
              aria-label="Close"
              className="absolute right-4 top-4 z-10 rounded-lg p-1.5 text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
            >
              <X className="size-4" aria-hidden />
            </button>
            <SrsTemplatePicker
              mode="regenerate"
              initialStandard={pickerStandard ?? report.standard}
              pending={report.startPending}
              error={report.startError}
              onStart={(standard) => void handleStart(standard)}
              onClearError={report.clearStartError}
            />
          </div>
        </div>
      ) : null}
    </section>
  );
}
