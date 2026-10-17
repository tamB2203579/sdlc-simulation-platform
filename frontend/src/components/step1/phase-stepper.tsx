"use client";

/**
 * Right panel: the Phase 1 build pipeline. A phase header plus three step
 * cards — ontology generation (type chips), GraphRAG build (stat tiles), and
 * graph verification (proceed CTA). Step statuses come from the project model.
 */

import { useState } from "react";
import { ArrowRight, Loader2, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import { type PhaseStep, type StepStatus } from "@/lib/step1-data";
import type { Ontology, OntologyType } from "@/lib/types";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

export type BuildState = "idle" | "building" | "done" | "error";

interface SelectedOntologyItem extends OntologyType {
  itemType: "entity" | "relation";
}

interface PhaseStepperProps {
  steps: PhaseStep[];
  ontology?: Ontology | null;
  entityTypes: string[];
  relationTypes: string[];
  stats: { nodes: number; edges: number; schemaTypes: number };
  isGeneratingOntology?: boolean;
  buildState: BuildState;
  buildProgress: number;
  buildMessage?: string;
  canBuild: boolean;
  onBuild: () => void;
  onProceed: () => void;
  className?: string;
}

export function PhaseStepper({
  steps,
  ontology,
  entityTypes,
  relationTypes,
  stats,
  isGeneratingOntology = false,
  buildState,
  buildProgress,
  buildMessage,
  canBuild,
  onBuild,
  onProceed,
  className,
}: PhaseStepperProps) {
  const { t } = useT();
  const [selectedItem, setSelectedItem] = useState<SelectedOntologyItem | null>(
    null,
  );
  const ontologyInProgress = isGeneratingOntology || steps[0].status === "in_progress";
  const ontologyDone = !ontologyInProgress && steps[0].status === "completed";

  function handleSelectEntity(typeName: string) {
    const found = ontology?.entity_types?.find((e) => e.name === typeName);
    setSelectedItem({
      name: found?.name ?? typeName,
      description:
        found?.description ??
        t("phase.ontology.entityTypeDesc", { name: typeName }),
      attributes: found?.attributes ?? [],
      examples: found?.examples ?? [],
      itemType: "entity",
    });
  }

  function handleSelectRelation(typeName: string) {
    const found = ontology?.edge_types?.find(
      (e) => e.name.toUpperCase() === typeName.toUpperCase(),
    );
    setSelectedItem({
      name: found?.name ?? typeName.toUpperCase(),
      description:
        found?.description ??
        t("phase.ontology.relationTypeDesc", { name: typeName.toUpperCase() }),
      attributes: found?.attributes ?? [],
      source_targets: found?.source_targets ?? [],
      itemType: "relation",
    });
  }

  return (
    <section
      className={cn(
        "rounded-xl bg-card p-5 ring-1 ring-foreground/10",
        className,
      )}
    >
      {/* Phase header */}
      <header className="mb-5 flex items-start justify-between gap-3">
        <div>
          <p className="flex items-center gap-2 font-mono text-[11px] font-semibold tracking-widest text-primary">
            <span className="size-2 rounded-full bg-primary" aria-hidden />
            {t("phase.label")}
          </p>
          <h1 className="mt-1 font-heading text-xl font-bold tracking-tight">
            {t("phase.title")}
          </h1>
        </div>
        <StatusBadge
          status={buildState === "done" ? "completed" : "in_progress"}
        />
      </header>

      <div className="space-y-4">
        {/* Step 01 — Ontology Generation */}
        <StepCard
          step={steps[0]}
          className={cn("relative", selectedItem && "min-h-[310px]")}
        >
          {ontologyInProgress ? (
            <div className="flex items-center gap-2.5 rounded-lg border border-border/70 bg-muted/40 px-3.5 py-4 text-muted-foreground">
              <Loader2 className="size-4 animate-spin text-primary shrink-0" aria-hidden />
              <span className="font-mono text-xs">
                {t("phase.ontology.generating")}
              </span>
            </div>
          ) : ontologyDone && (entityTypes.length > 0 || relationTypes.length > 0) ? (
            <>
              {/* Brand-themed Detail Popup when an Entity or Relation chip is clicked */}
              {selectedItem && (
                <div className="absolute top-[60px] right-4 bottom-4 left-4 z-10 flex flex-col overflow-hidden rounded-xl border border-primary/25 bg-card/98 shadow-lg ring-1 ring-primary/10 backdrop-blur-md animate-in fade-in slide-in-from-bottom-1 duration-150">
                  <div className="flex items-center justify-between border-b border-primary/15 bg-accent/70 px-4 py-2.5">
                    <div className="flex items-center gap-2.5">
                      <span
                        className={cn(
                          "rounded-md px-2 py-0.5 font-mono text-[10px] font-semibold tracking-wider uppercase shadow-2xs",
                          selectedItem.itemType === "entity"
                            ? "bg-gradient-brand text-primary-foreground"
                            : "border border-brand-secondary/40 bg-brand-secondary/15 text-primary",
                        )}
                      >
                        {selectedItem.itemType === "entity"
                          ? t("phase.ontology.entityBadge")
                          : t("phase.ontology.relationBadge")}
                      </span>
                      <span className="font-mono text-sm font-bold tracking-tight text-primary">
                        {selectedItem.name}
                      </span>
                    </div>
                    <button
                      type="button"
                      onClick={() => setSelectedItem(null)}
                      aria-label={t("phase.ontology.closeAria")}
                      className="inline-flex size-6 cursor-pointer items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-primary/10 hover:text-primary"
                    >
                      <X className="size-3.5" aria-hidden />
                    </button>
                  </div>

                  <div className="flex-1 space-y-4 overflow-y-auto p-4">
                    {selectedItem.description && (
                      <p className="border-b border-dashed border-primary/20 pb-3 text-xs leading-relaxed text-foreground/85">
                        {selectedItem.description}
                      </p>
                    )}

                    {selectedItem.attributes && selectedItem.attributes.length > 0 && (
                      <div>
                        <span className="mb-2 flex items-center gap-1.5 font-mono text-[10px] font-semibold tracking-widest text-primary uppercase">
                          <span className="size-1.5 rounded-full bg-brand-secondary" aria-hidden />
                          {t("phase.ontology.attributes")}
                        </span>
                        <div className="flex flex-col gap-1.5">
                          {selectedItem.attributes.map((attr) => (
                            <div
                              key={attr.name}
                              className="flex flex-wrap items-baseline gap-2 rounded-lg border border-border/80 bg-muted/60 px-3 py-2 text-xs"
                            >
                              <span className="font-mono font-semibold text-primary">
                                {attr.name}
                              </span>
                              <span className="rounded-md border border-primary/20 bg-accent px-1.5 py-0.5 font-mono text-[10px] font-medium text-accent-foreground">
                                {attr.type || t("phase.ontology.defaultType")}
                              </span>
                              {attr.description && (
                                <span className="min-w-[140px] flex-1 text-muted-foreground">
                                  {attr.description}
                                </span>
                              )}
                            </div>
                          ))}
                        </div>
                      </div>
                    )}

                    {selectedItem.examples && selectedItem.examples.length > 0 && (
                      <div>
                        <span className="mb-2 flex items-center gap-1.5 font-mono text-[10px] font-semibold tracking-widest text-primary uppercase">
                          <span className="size-1.5 rounded-full bg-chart-3" aria-hidden />
                          {t("phase.ontology.examples")}
                        </span>
                        <div className="flex flex-wrap gap-1.5">
                          {selectedItem.examples.map((ex) => (
                            <span
                              key={ex}
                              className="rounded-full border border-primary/25 bg-accent/70 px-2.5 py-0.5 font-mono text-[11px] font-medium text-accent-foreground"
                            >
                              {ex}
                            </span>
                          ))}
                        </div>
                      </div>
                    )}

                    {selectedItem.source_targets &&
                      selectedItem.source_targets.length > 0 && (
                        <div>
                          <span className="mb-2 flex items-center gap-1.5 font-mono text-[10px] font-semibold tracking-widest text-primary uppercase">
                            <span className="size-1.5 rounded-full bg-brand-secondary" aria-hidden />
                            {t("phase.ontology.connections")}
                          </span>
                          <div className="flex flex-col gap-1.5">
                            {selectedItem.source_targets.map((conn, idx) => (
                              <div
                                key={`${conn.source}-${conn.target}-${idx}`}
                                className="flex flex-wrap items-center gap-2 rounded-lg border border-primary/20 bg-accent/40 px-3 py-2 font-mono text-xs"
                              >
                                <span className="rounded-md border border-border bg-card px-2 py-0.5 font-semibold text-foreground shadow-2xs">
                                  {conn.source}
                                </span>
                                <ArrowRight
                                  className="size-3.5 shrink-0 text-brand-secondary"
                                  aria-hidden
                                />
                                <span className="rounded-md border border-primary/25 bg-card px-2 py-0.5 font-semibold text-primary shadow-2xs">
                                  {conn.target}
                                </span>
                              </div>
                            ))}
                          </div>
                        </div>
                      )}
                  </div>
                </div>
              )}

              <div
                className={cn(
                  "space-y-3 transition-opacity",
                  selectedItem && "pointer-events-none opacity-15",
                )}
              >
                {entityTypes.length > 0 && (
                  <TypeGroup label={t("phase.ontology.entityGroup")}>
                    {entityTypes.map((t) => (
                      <button
                        key={t}
                        type="button"
                        onClick={() => handleSelectEntity(t)}
                        className="cursor-pointer rounded-md border border-border bg-background px-2.5 py-1 text-xs font-medium text-foreground transition-all hover:-translate-y-px hover:border-primary/50 hover:bg-accent hover:text-accent-foreground hover:shadow-xs"
                      >
                        {t}
                      </button>
                    ))}
                  </TypeGroup>
                )}
                {relationTypes.length > 0 && (
                  <TypeGroup label={t("phase.ontology.relationGroup")}>
                    {relationTypes.map((t) => (
                      <button
                        key={t}
                        type="button"
                        onClick={() => handleSelectRelation(t)}
                        className="cursor-pointer rounded-md border border-primary/30 bg-primary/5 px-2.5 py-1 font-mono text-[11px] font-medium tracking-wide text-primary transition-all hover:-translate-y-px hover:border-primary/60 hover:bg-primary/15 hover:shadow-xs"
                      >
                        {t.toUpperCase()}
                      </button>
                    ))}
                  </TypeGroup>
                )}
              </div>
            </>
          ) : (
            <p className="font-mono text-[11px] text-muted-foreground">
              {t("phase.ontology.ready")}
            </p>
          )}
        </StepCard>

        {/* Step 02 — GraphRAG Build */}
        <StepCard step={steps[1]}>
          {buildState === "building" ? (
            <div className="space-y-2.5 rounded-lg border border-border/70 bg-muted/40 p-3.5">
              <div className="flex items-center justify-between text-xs font-mono">
                <span className="flex items-center gap-2 text-primary font-medium">
                  <Loader2 className="size-3.5 animate-spin" aria-hidden />
                  {buildMessage || t("phase.build.extracting")}
                </span>
                <span className="text-muted-foreground tabular-nums font-semibold">{buildProgress}%</span>
              </div>
              <Progress value={buildProgress} />
            </div>
          ) : buildState === "done" || steps[1].status === "completed" ? (
            <>
              <div className="grid grid-cols-3 gap-2.5">
                <StatTile value={stats.nodes} label={t("phase.build.entityNodes")} />
                <StatTile value={stats.edges} label={t("phase.build.relationEdges")} />
                <StatTile value={stats.schemaTypes} label={t("phase.build.schemaTypes")} />
              </div>
              <p className="font-mono text-[11px] text-chart-3">
                {t("phase.build.done")}
              </p>
            </>
          ) : steps[1].status === "pending" ? (
            <div className="rounded-lg border border-dashed border-border/70 p-3.5 text-center font-mono text-xs text-muted-foreground">
              {t("phase.build.waiting")}
            </div>
          ) : (
            <Button
              className="w-full"
              size="lg"
              variant={buildState === "error" ? "outline" : "default"}
              disabled={!canBuild}
              onClick={onBuild}
            >
              {buildState === "error"
                ? t("phase.build.retry")
                : t("phase.build.build")}
            </Button>
          )}
          {buildState === "error" && buildMessage && (
            <p className="font-mono text-[11px] text-destructive">{buildMessage}</p>
          )}
        </StepCard>

        {/* Step 03 — Graph Verification & Confirmation */}
        <StepCard step={steps[2]}>
          <Button
            className="w-full bg-gradient-brand font-semibold text-primary-foreground"
            size="lg"
            disabled={steps[2].status !== "ready"}
            onClick={onProceed}
          >
            {t("phase.proceed")}
          </Button>
        </StepCard>
      </div>
    </section>
  );
}

/** A single step card: index + title + status badge, then custom content. */
function StepCard({
  step,
  children,
  className,
}: {
  step: PhaseStep;
  children: React.ReactNode;
  className?: string;
}) {
  const { t } = useT();
  return (
    <article
      className={cn(
        "rounded-xl border border-border/80 bg-card p-4 ring-1 ring-foreground/5",
        className,
      )}
    >
      <div className="flex items-center gap-3">
        <span className="font-heading text-lg font-bold text-foreground/80">
          {step.index}
        </span>
        <h3 className="flex-1 font-heading text-base font-semibold">
          {t(`phase.steps.${step.index}.title`)}
        </h3>
        <StatusBadge status={step.status} />
      </div>
      <p className="mt-1.5 text-sm text-muted-foreground">
        {t(`phase.steps.${step.index}.description`)}
      </p>
      <div className="mt-3.5 space-y-3">{children}</div>
    </article>
  );
}

/** Labeled sub-box grouping a row of chips (wraps). */
function TypeGroup({
  label,
  children,
}: {
  label: string;
  children: React.ReactNode;
}) {
  return (
    <div className="rounded-lg border border-border/70 p-3">
      <p className="mb-2 font-mono text-[11px] font-medium tracking-widest text-muted-foreground">
        {label.toUpperCase()}
      </p>
      <div className="flex flex-wrap gap-2">{children}</div>
    </div>
  );
}

/** A metric tile: large tabular number over a mono caption. */
function StatTile({ value, label }: { value: number; label: string }) {
  return (
    <div className="rounded-lg border border-border/70 px-2 py-3 text-center">
      <div className="font-heading text-2xl font-bold tabular-nums text-primary">
        {value}
      </div>
      <div className="mt-1 font-mono text-[10px] tracking-wide text-muted-foreground">
        {label.toUpperCase()}
      </div>
    </div>
  );
}

/** Color-coded status pill. Color is paired with text so meaning is not color-only. */
function StatusBadge({ status }: { status: StepStatus }) {
  const { t } = useT();
  const styles: Record<StepStatus, string> = {
    completed:
      "border-chart-3/40 bg-chart-3/10 text-chart-3",
    in_progress:
      "border-amber-400/50 bg-amber-400/10 text-amber-600 dark:text-amber-400",
    ready: "border-primary/40 bg-primary/10 text-primary",
    pending: "border-border bg-muted text-muted-foreground",
  };
  return (
    <span
      className={cn(
        "inline-flex shrink-0 items-center rounded-md border px-2 py-0.5 font-mono text-[10px] font-semibold tracking-wide uppercase",
        styles[status],
      )}
    >
      {t(`phase.status.${status}`)}
    </span>
  );
}
