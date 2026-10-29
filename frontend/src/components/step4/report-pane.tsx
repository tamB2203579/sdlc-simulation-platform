"use client";

/**
 * Right pane — the SRS editor frame.
 *
 * Both bodies are placeholders for now, but the header switch between the
 * document editor and the diagram canvas is real, so the shell and the view
 * state will not move when the editor logic lands.
 */

import { useEffect, useState } from "react";
import { FileText, Workflow, type LucideIcon } from "lucide-react";

import { getReportBySimulation } from "@/api/report";
import { DesignModelsPanel } from "@/components/step4/design-models-panel";
import { ExportArtifactsDropdown } from "@/components/step4/export-artifacts-dropdown";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

type ReportView = "srs" | "diagram";

const VIEWS: { id: ReportView; Icon: LucideIcon }[] = [
  { id: "srs", Icon: FileText },
  { id: "diagram", Icon: Workflow },
];

function Placeholder({ Icon, title, hint }: { Icon: LucideIcon; title: string; hint: string }) {
  return (
    <div className="flex h-full flex-col items-center justify-center gap-3 rounded-xl border border-dashed border-border/80 bg-muted/20 px-6 text-center">
      <span className="flex size-11 items-center justify-center rounded-full border border-border bg-background text-muted-foreground">
        <Icon className="size-5" aria-hidden />
      </span>
      <div className="space-y-1">
        <p className="font-heading text-sm font-semibold">{title}</p>
        <p className="max-w-xs text-xs leading-relaxed text-muted-foreground">{hint}</p>
      </div>
    </div>
  );
}

export function ReportPane({
  className,
  inert,
  simulationId,
}: {
  className?: string;
  /** True while the pane is collapsed to zero width by a sibling view. */
  inert?: boolean;
  /** Resolves the report for this simulation (diagrams + export need its id). */
  simulationId?: string;
}) {
  const { t } = useT();
  const [view, setView] = useState<ReportView>("srs");
  const [reportId, setReportId] = useState<string | null>(null);
  const ViewIcon = VIEWS.find(({ id }) => id === view)?.Icon ?? FileText;

  // Resolve the latest report for this simulation so diagrams + export can target it.
  useEffect(() => {
    if (!simulationId) return;
    let active = true;
    getReportBySimulation(simulationId)
      .then((r) => active && setReportId(r.report_id))
      .catch(() => active && setReportId(null));
    return () => {
      active = false;
    };
  }, [simulationId]);

  return (
    <section
      className={cn(
        "min-h-0 flex-col overflow-hidden rounded-xl bg-card ring-1 ring-foreground/10",
        className,
      )}
      inert={inert}
    >
      <header className="flex shrink-0 items-center justify-between gap-3 border-b border-border/70 px-5 py-4">
        <div className="flex min-w-0 items-center gap-2.5">
          <span className="flex size-7 shrink-0 items-center justify-center rounded-lg border border-border bg-background text-muted-foreground">
            <ViewIcon className="size-3.5" aria-hidden />
          </span>
          <div className="min-w-0">
            <h2 className="truncate font-heading text-sm font-semibold leading-tight">
              {t("step4.report.title")}
            </h2>
            <p className="truncate font-mono text-[11px] tracking-wide text-muted-foreground">
              {t(`step4.report.views.${view}`)}
            </p>
          </div>
        </div>

        <div className="flex shrink-0 items-center gap-2">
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
                    "inline-flex size-8 cursor-pointer items-center justify-center rounded-md transition-all duration-200 active:scale-95",
                    active
                      ? "bg-card text-foreground shadow-sm ring-1 ring-foreground/10"
                      : "text-muted-foreground hover:bg-card/50 hover:text-foreground",
                  )}
                >
                  <Icon className="size-4" aria-hidden />
                </button>
              );
            })}
          </div>
          <ExportArtifactsDropdown reportId={reportId} />
        </div>
      </header>

      <div className="min-h-0 flex-1 p-4">
        {view === "srs" ? (
          <Placeholder
            Icon={FileText}
            title={t("step4.report.placeholder")}
            hint={t("step4.report.placeholderHint")}
          />
        ) : (
          <DesignModelsPanel reportId={reportId} className="h-full" />
        )}
      </div>
    </section>
  );
}
