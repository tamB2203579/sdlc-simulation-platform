"use client";

/**
 * Right panel: Step 1's knowledge base build panel. Renders three step cards
 * on the workspace background — ontology generation (type chips), GraphRAG
 * build (stat tiles), and graph verification (proceed CTA). Step statuses come
 * from the project model; the phase title and status live in the top bar.
 */

import { useState } from "react";
import { Loader2 } from "lucide-react";
import {
  ConnectionPill,
  DetailLabel,
  KindBadge,
  PopupCloseButton,
} from "@/components/common/detail-popup";
import { Button } from "@/components/ui/button";
import {
  PhaseHeaderCard,
  PhaseStatusBadge,
  PhaseStepCard,
  type PhaseStepStatus,
} from "@/components/common/phase-stepper";
import type { Ontology, OntologyType } from "@/lib/types";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

export type BuildState = "idle" | "building" | "done" | "error";

/** One Phase 1 step card: its ordinal (also the i18n key) and status. */
export interface PhaseStep {
  index: string;
  status: PhaseStepStatus;
}

interface SelectedOntologyItem extends OntologyType {
  itemType: "entity" | "relation";
}

interface KnowledgeBasePanelProps {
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
  /** True while the next step's session is being opened. */
  proceeding?: boolean;
  className?: string;
}

export function KnowledgeBasePanel({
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
  proceeding = false,
  className,
}: KnowledgeBasePanelProps) {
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
    <div className={cn("space-y-4", className)}>
        <PhaseHeaderCard
          label={t("phase.label")}
          title={t("phase.title")}
          badge={
            <PhaseStatusBadge
              status={buildState === "done" ? "completed" : "in_progress"}
            />
          }
        />

        {/* Step 01 — Ontology Generation */}
        <PhaseStepCard
          index={steps[0].index}
          titleKey={`phase.steps.${steps[0].index}.title`}
          descriptionKey={`phase.steps.${steps[0].index}.description`}
          status={steps[0].status}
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
                      <KindBadge primary={selectedItem.itemType === "entity"}>
                        {selectedItem.itemType === "entity"
                          ? t("phase.ontology.entityBadge")
                          : t("phase.ontology.relationBadge")}
                      </KindBadge>
                      <span className="font-mono text-sm font-bold tracking-tight text-primary">
                        {selectedItem.name}
                      </span>
                    </div>
                    <PopupCloseButton
                      onClick={() => setSelectedItem(null)}
                      label={t("phase.ontology.closeAria")}
                    />
                  </div>

                  <div className="flex-1 space-y-4 overflow-y-auto p-4">
                    {selectedItem.description && (
                      <p className="border-b border-dashed border-primary/20 pb-3 text-xs leading-relaxed text-foreground/85">
                        {selectedItem.description}
                      </p>
                    )}

                    {selectedItem.attributes && selectedItem.attributes.length > 0 && (
                      <div>
                        <DetailLabel>{t("phase.ontology.attributes")}</DetailLabel>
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
                        <DetailLabel tone="tertiary">{t("phase.ontology.examples")}</DetailLabel>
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
                          <DetailLabel>{t("phase.ontology.connections")}</DetailLabel>
                          <div className="flex flex-col gap-1.5">
                            {selectedItem.source_targets.map((conn, idx) => (
                              <ConnectionPill
                                key={`${conn.source}-${conn.target}-${idx}`}
                                source={conn.source}
                                target={conn.target}
                              />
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
        </PhaseStepCard>

        {/* Step 02 — GraphRAG Build. While building, the card body stays empty
            (progress streams to the system dashboard); its badge polls the %. */}
        <PhaseStepCard
          index={steps[1].index}
          titleKey={`phase.steps.${steps[1].index}.title`}
          descriptionKey={`phase.steps.${steps[1].index}.description`}
          status={steps[1].status}
          badge={
            buildState === "building" ? (
              <span className="inline-flex shrink-0 items-center gap-1.5 rounded-md border border-amber-400/50 bg-amber-400/10 px-2 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-wide tabular-nums text-amber-600 dark:text-amber-400">
                <Loader2 className="size-3 animate-spin" aria-hidden />
                {Math.round(buildProgress)}%
              </span>
            ) : undefined
          }
        >
          {buildState === "building" ? null : (
            <>
              {buildState === "done" || steps[1].status === "completed" ? (
                <div className="grid grid-cols-3 gap-2.5">
                  <StatTile value={stats.nodes} label={t("phase.build.entityNodes")} />
                  <StatTile value={stats.edges} label={t("phase.build.relationEdges")} />
                  <StatTile
                    value={stats.schemaTypes}
                    label={t("phase.build.schemaTypes")}
                  />
                </div>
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
                <p className="font-mono text-[11px] text-destructive">
                  {buildMessage}
                </p>
              )}
            </>
          )}
        </PhaseStepCard>

        {/* Step 03 — Graph Verification & Confirmation */}
        <PhaseStepCard
          index={steps[2].index}
          titleKey={`phase.steps.${steps[2].index}.title`}
          descriptionKey={`phase.steps.${steps[2].index}.description`}
          status={steps[2].status}
        >
          <Button
            className="w-full bg-gradient-brand font-semibold text-primary-foreground"
            size="lg"
            disabled={steps[2].status !== "ready" || proceeding}
            onClick={onProceed}
          >
            {proceeding && <Loader2 className="size-4 animate-spin" />}
            {t("phase.proceed")}
          </Button>
        </PhaseStepCard>
    </div>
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
