"use client";

/**
 * Right panel — the environment-setup pipeline.
 *
 * Mirrors `KnowledgeBasePanel`: three step cards on the workspace
 * background (personas, meeting setup, rounds & launch) plus the persona detail
 * modal. The phase title and status pill live in the top bar. Session state
 * stays in `Step2Workspace`; this file owns only presentation and modal state.
 */

import { useState } from "react";
import { createPortal } from "react-dom";
import { useRouter } from "next/navigation";
import {
  ArrowLeftIcon,
  ClockIcon,
  Loader2Icon,
  PlayIcon,
} from "lucide-react";

import type { AgentProfile } from "@/api/simulation";
import {
  PhaseHeaderCard,
  PhaseStepCard,
  type PhaseStepStatus,
} from "@/components/common/phase-stepper";
import {
  DetailLabel,
  KindBadge,
  PopupCloseButton,
} from "@/components/common/detail-popup";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Textarea } from "@/components/ui/textarea";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

import {
  ALLOWED_MAX_ROUNDS,
  ALLOWED_MIN_ROUNDS,
  SECONDS_PER_ROUND,
  type Draft,
  type DraftPost,
  type Phase,
  type SetupPanelProps,
} from "./types";

export {
  ALLOWED_MAX_ROUNDS,
  ALLOWED_MIN_ROUNDS,
  SECONDS_PER_ROUND,
  type Draft,
  type DraftPost,
  type Phase,
  type SetupPanelProps,
};

export function SetupPanel({
  phase,
  stage,
  profiles,
  draft,
  setDraft,
  errorText,
  saving,
  rounds,
  recommended,
  projectId,
  onStart,
}: SetupPanelProps) {
  const { t } = useT();
  const router = useRouter();
  const [selected, setSelected] = useState<AgentProfile | null>(null);

  const isReady = phase === "ready";
  const topics = draft ? draft.hotTopics.filter((s) => s.trim()) : [];

  // Per-step status for the numbered step cards (mirrors the knowledge base pipeline).
  const profilesDone =
    phase === "ready" || stage === "generating_config" || profiles.length >= 3;
  const personaStatus: PhaseStepStatus =
    phase === "failed" && !profilesDone
      ? "failed"
      : profilesDone
        ? "completed"
        : phase === "preparing"
          ? "in_progress"
          : "pending";
  const setupStatus: PhaseStepStatus =
    phase === "failed" && profilesDone
      ? "failed"
      : phase === "ready"
        ? "completed"
        : stage === "generating_config"
          ? "in_progress"
          : "pending";
  const launchStatus: PhaseStepStatus = isReady ? "ready" : "pending";

  return (
    <>
      <div className="space-y-4">
        <PhaseHeaderCard
          label={t("step2.phaseLabel")}
          title={t("step2.title")}
          badge={<PhaseBadge phase={phase} stage={stage} t={t} />}
        />

        {phase === "failed" && (
          <div className="rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive">
            {errorText || t("step2.toast.prepareFailed")}
          </div>
        )}

          {/* Stakeholder Personas */}
          <PhaseStepCard
            index="01"
            titleKey="step2.steps.1.title"
            descriptionKey="step2.steps.1.description"
            status={personaStatus}
          >
            {profiles.length === 0 && phase !== "ready" ? (
              <LoadingRow label={t("step2.steps.1.loading")} />
            ) : (
              <div className="grid gap-3 sm:grid-cols-2">
                {(profiles.length ? profiles : placeholders()).map((p) => (
                  <PersonaCard
                    key={p.agent_id}
                    profile={p}
                    loading={!profiles.length}
                    onOpen={() => profiles.length && setSelected(p)}
                    detailLabel={t("step2.personas.viewDetail")}
                  />
                ))}
              </div>
            )}
          </PhaseStepCard>

          {/* Meeting Setup */}
          <PhaseStepCard
            index="02"
            titleKey="step2.steps.2.title"
            descriptionKey="step2.steps.2.description"
            status={setupStatus}
          >
            {!draft ? (
              setupStatus === "in_progress" ? (
                <LoadingRow label={t("step2.steps.2.loading")} />
              ) : (
                <SkeletonLines />
              )
            ) : (
              <>
                <div className="space-y-1">
                  <label className="font-mono text-[11px] uppercase tracking-widest text-muted-foreground">
                    {t("step2.seed.narrative")}
                  </label>
                  <Textarea
                    value={draft.narrative}
                    disabled={!isReady}
                    onChange={(e) =>
                      setDraft((d) =>
                        d ? { ...d, narrative: e.target.value } : d,
                      )
                    }
                    className="min-h-16 resize-y bg-muted/40 text-sm"
                  />
                </div>
                <div className="space-y-1.5">
                  <label className="font-mono text-[11px] uppercase tracking-widest text-muted-foreground">
                    {t("step2.seed.topics")}
                  </label>
                  {topics.length ? (
                    <div className="flex flex-wrap gap-1.5">
                      {topics.map((topic) => (
                        <span
                          key={topic}
                          className="inline-flex items-center rounded-full border border-primary/25 bg-primary/5 px-2.5 py-0.5 font-mono text-[11px] font-medium tracking-wide text-primary"
                        >
                          #{topic}
                        </span>
                      ))}
                    </div>
                  ) : (
                    <p className="text-sm text-muted-foreground">
                      {t("step2.seed.noTopics")}
                    </p>
                  )}
                </div>
              </>
            )}
          </PhaseStepCard>

          {/* Rounds & Launch */}
          <PhaseStepCard
            index="03"
            titleKey="step2.steps.3.title"
            descriptionKey="step2.steps.3.description"
            status={launchStatus}
          >
            <div className="space-y-2.5 rounded-lg border border-border/70 bg-muted/40 p-3.5">
              <div className="flex items-end justify-between">
                <div className="space-y-1">
                  <label className="font-mono text-[11px] uppercase tracking-widest text-muted-foreground">
                    {t("step2.estimate.rounds")}
                  </label>
                  <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
                    <ClockIcon className="size-3.5" />
                    <span className="font-medium text-foreground">
                      {t("step2.estimate.duration", {
                        minutes: Math.ceil((rounds * SECONDS_PER_ROUND) / 60),
                      })}
                    </span>
                  </p>
                </div>
                <div className="flex flex-col items-end gap-1">
                  <span className="flex items-baseline gap-1">
                    <span className="font-heading text-xl font-bold text-foreground">
                      {rounds || "–"}
                    </span>
                    <span className="text-xs text-muted-foreground">
                      {t("step2.estimate.roundsUnit")}
                    </span>
                  </span>
                  {recommended !== null && rounds === recommended && (
                    <span className="inline-flex items-center rounded-md border border-primary/40 bg-primary/10 px-2 py-0.5 font-mono text-[10px] font-semibold tracking-wide uppercase text-primary">
                      {t("step2.estimate.recommended")}
                    </span>
                  )}
                </div>
              </div>
              <input
                type="range"
                min={ALLOWED_MIN_ROUNDS}
                max={ALLOWED_MAX_ROUNDS}
                value={rounds || ALLOWED_MIN_ROUNDS}
                disabled={!isReady || !draft}
                onChange={(e) =>
                  setDraft((d) =>
                    d ? { ...d, recommendedRounds: Number(e.target.value) } : d,
                  )
                }
                style={{ accentColor: "var(--primary)" }}
                className="w-full cursor-pointer disabled:cursor-not-allowed disabled:opacity-50"
              />
              <div className="flex items-center justify-between font-mono text-sm text-muted-foreground">
                <span>{ALLOWED_MIN_ROUNDS}</span>
                <span>{ALLOWED_MAX_ROUNDS}</span>
              </div>
              <p className="text-xs text-muted-foreground">
                {t("step2.estimate.suggestNote")}
              </p>

              <div className="space-y-2 border-t border-border/60 pt-2.5">
                <p className="font-mono text-[11px] uppercase tracking-widest text-muted-foreground">
                  {t("step2.adaptive.title")}
                </p>
                <div className="grid grid-cols-3 gap-2">
                  {(
                    [
                      { key: "k", field: "convergenceRounds", min: 1, max: 5, step: 1, scale: 1 },
                      { key: "epsilon", field: "convergenceEpsilon", min: 0, max: 50, step: 1, scale: 100 },
                      { key: "extra", field: "extraRounds", min: 0, max: 10, step: 1, scale: 1 },
                    ] as const
                  ).map(({ key, field, min, max, step, scale }) => (
                    <label key={key} className="space-y-1">
                      <span className="block text-[11px] text-muted-foreground">{t(`step2.adaptive.${key}`)}</span>
                      <input
                        type="number"
                        min={min}
                        max={max}
                        step={step}
                        disabled={!isReady || !draft}
                        value={draft ? Math.round(draft[field] * scale) : ""}
                        onChange={(e) => {
                          const value = Math.min(max, Math.max(min, Number(e.target.value) || 0));
                          setDraft((d) => (d ? { ...d, [field]: value / scale } : d));
                        }}
                        className="h-8 w-full rounded-md border border-border bg-background px-2 text-sm disabled:opacity-50"
                      />
                    </label>
                  ))}
                </div>
                <p className="text-xs text-muted-foreground">{t("step2.adaptive.note", { max: ALLOWED_MAX_ROUNDS })}</p>
              </div>
            </div>

            <div className="flex items-center gap-3">
              <Button
                type="button"
                variant="outline"
                onClick={() => router.push(`/project/${projectId}`)}
                disabled={!projectId}
                className="h-11 flex-1 justify-center"
              >
                <ArrowLeftIcon className="size-4" />
                {t("step2.actions.back")}
              </Button>
              <Button
                type="button"
                disabled={!isReady || saving}
                onClick={onStart}
                className="h-11 flex-1 justify-center bg-gradient-brand font-semibold text-primary-foreground"
              >
                {saving ? (
                  <Loader2Icon className="size-4 animate-spin" />
                ) : (
                  <PlayIcon className="size-4" />
                )}
                {t("step2.actions.start")}
              </Button>
            </div>
          </PhaseStepCard>
      </div>

      {/* Portalled to <body> so the transformed split layout can't trap it. */}
      {selected &&
        createPortal(
          <PersonaModal
            profile={selected}
            onClose={() => setSelected(null)}
            t={t}
          />,
          document.body,
        )}
    </>
  );
}

/** Full display name for a role; the backend uses the short "BA" code. */
function roleLabel(role: string): string {
  return role === "BA" ? "Business Analyst" : role;
}

/** Per-role accent classes (full class names so Tailwind JIT keeps them). */
function roleStyle(role: string): { chip: string; strip: string; avatar: string } {
  switch (role) {
    case "Customer":
      return {
        chip: "bg-brand-primary/15 text-brand-primary",
        strip: "bg-brand-primary",
        avatar: "bg-brand-primary/15 text-brand-primary",
      };
    case "BA":
      return {
        chip: "bg-brand-secondary/15 text-brand-secondary",
        strip: "bg-brand-secondary",
        avatar: "bg-brand-secondary/15 text-brand-secondary",
      };
    case "Domain Expert":
      return {
        chip: "bg-slate-500/15 text-slate-600 dark:text-slate-300",
        strip: "bg-slate-400",
        avatar: "bg-slate-500/15 text-slate-600 dark:text-slate-300",
      };
    default:
      return {
        chip: "bg-muted text-muted-foreground",
        strip: "bg-muted-foreground",
        avatar: "bg-muted text-muted-foreground",
      };
  }
}

/** A muted "in progress" row with a spinner, like the knowledge base's generating state. */
function LoadingRow({ label }: { label: string }) {
  return (
    <div className="flex items-center gap-2.5 rounded-lg border border-border/70 bg-muted/40 px-3.5 py-4 text-muted-foreground">
      <Loader2Icon className="size-4 shrink-0 animate-spin text-primary" aria-hidden />
      <span className="font-mono text-xs">{label}</span>
    </div>
  );
}

function PhaseBadge({
  phase,
  stage,
  t,
}: {
  phase: Phase;
  stage: string | null;
  t: (k: string, v?: Record<string, string | number>) => string;
}) {
  const base =
    "inline-flex shrink-0 items-center gap-1.5 rounded-md border px-2 py-0.5 font-mono text-[10px] font-semibold tracking-wide uppercase";
  if (phase === "ready") {
    return (
      <span className={cn(base, "border-chart-3/40 bg-chart-3/10 text-chart-3")}>
        <span className="size-1.5 rounded-full bg-chart-3" aria-hidden />
        {t("step2.phase.ready")}
      </span>
    );
  }
  if (phase === "failed") {
    return (
      <span
        className={cn(base, "border-destructive/40 bg-destructive/10 text-destructive")}
      >
        {t("step2.phase.failed")}
      </span>
    );
  }
  const label =
    stage === "generating_config"
      ? t("step2.phase.generatingConfig")
      : t("step2.phase.generatingProfiles");
  return (
    <span
      className={cn(
        base,
        "border-amber-400/50 bg-amber-400/10 text-amber-600 dark:text-amber-400",
      )}
    >
      <Loader2Icon className="size-3 animate-spin" />
      {label}
    </span>
  );
}

function PersonaCard({
  profile,
  loading,
  onOpen,
  detailLabel,
}: {
  profile: AgentProfile;
  loading: boolean;
  onOpen: () => void;
  detailLabel: string;
}) {
  const style = roleStyle(profile.role);
  const initial = (profile.name || profile.role || "?").trim().charAt(0).toUpperCase();
  return (
    <Card
      className={cn(
        "group relative flex flex-col gap-3 overflow-hidden p-4 transition-all",
        !loading &&
          "cursor-pointer hover:-translate-y-0.5 hover:border-primary/40 hover:shadow-md",
      )}
      onClick={onOpen}
    >
      <span aria-hidden className={cn("absolute inset-x-0 top-0 h-1", style.strip)} />
      <div className="flex items-center gap-3 pt-1">
        <span
          className={cn(
            "flex size-10 shrink-0 items-center justify-center rounded-full font-heading text-base font-bold",
            style.avatar,
          )}
        >
          {loading ? "·" : initial}
        </span>
        <div className="min-w-0">
          <p className="truncate font-heading font-bold text-foreground">
            {loading ? "…" : profile.name}
          </p>
          <span
            className={cn(
              "inline-block rounded-full px-2 py-0.5 font-mono text-[11px]",
              style.chip,
            )}
          >
            {roleLabel(profile.role)}
          </span>
        </div>
      </div>
      <p className="line-clamp-3 min-h-[3rem] text-sm text-muted-foreground">
        {loading ? "" : profile.bio || profile.persona || ""}
      </p>
      {!loading && (
        <span className="mt-auto font-mono text-xs text-primary opacity-0 transition-opacity group-hover:opacity-100">
          {detailLabel} →
        </span>
      )}
    </Card>
  );
}

function PersonaModal({
  profile,
  onClose,
  t,
}: {
  profile: AgentProfile;
  onClose: () => void;
  t: (k: string) => string;
}) {
  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
      onClick={onClose}
    >
      <div
        className="flex max-h-[80vh] w-full max-w-lg flex-col overflow-hidden rounded-xl border border-primary/25 bg-card shadow-lg ring-1 ring-primary/10 backdrop-blur-md duration-150 animate-in fade-in slide-in-from-bottom-1"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header — mirrors the knowledge base detail popup */}
        <div className="flex items-center justify-between gap-2.5 border-b border-primary/15 bg-accent/70 px-4 py-2.5">
          <div className="flex min-w-0 items-center gap-2.5">
            <KindBadge primary>{roleLabel(profile.role)}</KindBadge>
            <span className="truncate font-mono text-sm font-bold tracking-tight text-primary">
              {profile.name}
            </span>
          </div>
          <PopupCloseButton onClick={onClose} label={t("step2.personas.close")} />
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto p-4">
          {profile.bio && (
            <p className="border-b border-dashed border-primary/20 pb-3 text-xs leading-relaxed text-foreground/85">
              {profile.bio}
            </p>
          )}
          {profile.persona && (
            <div>
              <DetailLabel>{t("step2.personas.persona")}</DetailLabel>
              <p className="text-xs leading-relaxed text-foreground/85">
                {profile.persona}
              </p>
            </div>
          )}
          {profile.goals && profile.goals.length > 0 && (
            <div>
              <DetailLabel tone="tertiary">{t("step2.personas.goals")}</DetailLabel>
              <ul className="list-disc space-y-1 pl-4 text-xs text-foreground/85">
                {profile.goals.map((g, i) => (
                  <li key={i}>{g}</li>
                ))}
              </ul>
            </div>
          )}
          {profile.preferred_actions && profile.preferred_actions.length > 0 && (
            <div>
              <DetailLabel>{t("step2.personas.actions")}</DetailLabel>
              <div className="flex flex-wrap gap-1.5">
                {profile.preferred_actions.map((a) => (
                  <span
                    key={a}
                    className="rounded-full border border-primary/25 bg-accent/70 px-2.5 py-0.5 font-mono text-[11px] font-medium text-accent-foreground"
                  >
                    {a}
                  </span>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

function SkeletonLines() {
  return <div className="h-16 animate-pulse rounded-md bg-muted/60" />;
}

function placeholders(): AgentProfile[] {
  return [
    { agent_id: 0, role: "Customer", name: "…" },
    { agent_id: 1, role: "BA", name: "…" },
    { agent_id: 2, role: "Domain Expert", name: "…" },
  ];
}
