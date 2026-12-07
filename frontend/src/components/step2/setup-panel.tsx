"use client";

/** Environment-setup panel (personas, meeting setup, rounds & launch); state lives in `Step2Workspace`. */

import { useId, useState, type FormEvent } from "react";
import { createPortal } from "react-dom";
import { useRouter } from "next/navigation";
import {
  ArrowLeftIcon,
  ClockIcon,
  Loader2Icon,
  NotebookTextIcon,
  PlayIcon,
  PlusIcon,
} from "lucide-react";
import { toast } from "sonner";

import { ApiError } from "@/api/client";
import type { AgentProfile, CustomPersonaInput, RoleCategory } from "@/api/simulation";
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
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { useT } from "@/lib/i18n";
import { roleLabel } from "@/lib/role-label";
import { ACTION_LABEL_KEY, type SrsActionType } from "@/components/step3/types";
import { cn } from "@/lib/utils";

import {
  SECONDS_PER_ROUND,
  type Draft,
  type DraftPost,
  type Phase,
  type SetupPanelProps,
} from "./types";

export {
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
  saving,
  rounds,
  roundLimits,
  recommended,
  projectId,
  onStart,
  canAddPersona,
  onAddPersona,
}: SetupPanelProps) {
  const { t } = useT();
  const router = useRouter();
  const adaptiveId = useId();
  const [selected, setSelected] = useState<AgentProfile | null>(null);
  const [adding, setAdding] = useState(false);

  const isReady = phase === "ready";
  const agenda = draft?.narrative.trim();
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
            {t("step2.toast.prepareFailed")}
          </div>
        )}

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
                {canAddPersona && profiles.length > 0 && (
                  <AddPersonaCard onOpen={() => setAdding(true)} t={t} />
                )}
              </div>
            )}
          </PhaseStepCard>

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
                <section className="space-y-2 rounded-lg border border-border p-4">
                  <h4 className="flex items-center gap-2 font-heading text-sm font-semibold text-foreground">
                    <NotebookTextIcon className="size-4 shrink-0 text-primary" aria-hidden />
                    {t("step2.seed.narrative")}
                  </h4>
                  <p
                    className={cn(
                      "text-sm leading-relaxed wrap-anywhere whitespace-pre-wrap",
                      agenda ? "text-foreground" : "text-muted-foreground",
                    )}
                  >
                    {agenda || t("step2.seed.noNarrative")}
                  </p>
                </section>
                <div className="space-y-1.5">
                  <label className="text-[11px] uppercase tracking-widest text-muted-foreground">
                    {t("step2.seed.topics")}
                  </label>
                  {topics.length ? (
                    <ul className="flex flex-wrap items-start gap-1.5">
                      {topics.map((topic) => (
                        <li
                          key={topic}
                          className="min-w-0 max-w-full rounded-md border border-primary/25 bg-primary/5 px-2.5 py-1 text-[11px] font-medium tracking-wide wrap-anywhere text-primary"
                        >
                          #{topic}
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="text-sm text-muted-foreground">
                      {t("step2.seed.noTopics")}
                    </p>
                  )}
                </div>
              </>
            )}
          </PhaseStepCard>

          <PhaseStepCard
            index="03"
            titleKey="step2.steps.3.title"
            descriptionKey="step2.steps.3.description"
            status={launchStatus}
          >
            <div className="space-y-2.5 rounded-lg border border-border/70 bg-muted/40 p-3.5">
              <div className="flex items-end justify-between">
                <div className="space-y-1">
                  <label className="text-[11px] uppercase tracking-widest text-muted-foreground">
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
                    <span className="inline-flex items-center rounded-md border border-primary/40 bg-primary/10 px-2 py-0.5 text-[10px] font-semibold tracking-wide uppercase text-primary">
                      {t("step2.estimate.recommended")}
                    </span>
                  )}
                </div>
              </div>
              <input
                type="range"
                min={roundLimits?.min}
                max={roundLimits?.max}
                step={1}
                value={rounds || roundLimits?.min || 0}
                disabled={!isReady || !draft || !roundLimits}
                onChange={(e) =>
                  setDraft((d) =>
                    d ? { ...d, recommendedRounds: Number(e.target.value) } : d,
                  )
                }
                style={{ accentColor: "var(--primary)" }}
                className="w-full cursor-pointer disabled:cursor-not-allowed disabled:opacity-50"
              />
              <div className="flex items-center justify-between font-mono text-sm text-muted-foreground">
                <span>{roundLimits?.min ?? "–"}</span>
                <span>{roundLimits?.max ?? "–"}</span>
              </div>
              <p className="text-xs text-muted-foreground">
                {t("step2.estimate.suggestNote")}
              </p>

              <div className="space-y-2 border-t border-border/60 pt-2.5">
                <p className="text-[11px] uppercase tracking-widest text-muted-foreground">
                  {t("step2.adaptive.title")}
                </p>
                <div className="grid gap-3 sm:grid-cols-3">
                  {(
                    [
                      { key: "k", field: "convergenceRounds", min: 1, max: 5, step: 1, scale: 1 },
                      { key: "epsilon", field: "convergenceEpsilon", min: 0, max: 50, step: 1, scale: 100 },
                      { key: "extra", field: "extraRounds", min: 0, max: 10, step: 1, scale: 1 },
                    ] as const
                  ).map(({ key, field, min, max, step, scale }) => (
                    <div key={key} className="space-y-1">
                      <label htmlFor={`${adaptiveId}-${key}`} className="block text-[11px] text-muted-foreground">
                        {t(`step2.adaptive.${key}`)}
                      </label>
                      <input
                        id={`${adaptiveId}-${key}`}
                        aria-describedby={`${adaptiveId}-${key}-hint`}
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
                      <p id={`${adaptiveId}-${key}-hint`} className="text-[11px] leading-relaxed text-muted-foreground">
                        {t(`step2.adaptive.${key}Hint`)}
                      </p>
                    </div>
                  ))}
                </div>
                <p className="text-xs text-muted-foreground">{t("step2.adaptive.note", { max: roundLimits?.max ?? "–" })}</p>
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
                disabled={!isReady || !draft || !roundLimits || saving}
                onClick={onStart}
                className="h-11 flex-1 justify-center bg-primary font-semibold text-primary-foreground"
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
      {adding &&
        createPortal(
          <CustomPersonaModal onSubmit={onAddPersona} onClose={() => setAdding(false)} t={t} />,
          document.body,
        )}
    </>
  );
}

/** Dashed "plus" card at the end of the persona grid that opens the custom role form. */
function AddPersonaCard({ onOpen, t }: { onOpen: () => void; t: (k: string) => string }) {
  return (
    <button
      type="button"
      onClick={onOpen}
      className="flex min-h-36 flex-col items-center justify-center gap-2 rounded-xl border-2 border-dashed border-border p-4 text-muted-foreground transition-colors hover:border-primary/50 hover:bg-primary/5 hover:text-primary focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none"
    >
      <span className="flex size-10 items-center justify-center rounded-full bg-muted">
        <PlusIcon className="size-5" aria-hidden />
      </span>
      <span className="font-heading text-sm font-semibold">{t("step2.personas.add")}</span>
      <span className="text-center text-xs">{t("step2.personas.addHint")}</span>
    </button>
  );
}

const ROLE_CATEGORIES: (RoleCategory | "other")[] = ["Customer", "BA", "Domain Expert", "other"];

/** Form for a custom stakeholder role; closing it discards the entries and leaves the roster as it was. */
function CustomPersonaModal({
  onSubmit,
  onClose,
  t,
}: {
  onSubmit: (input: CustomPersonaInput) => Promise<void>;
  onClose: () => void;
  t: (k: string) => string;
}) {
  const [category, setCategory] = useState<RoleCategory | "other">("Customer");
  const [otherCategory, setOtherCategory] = useState("");
  const [role, setRole] = useState("");
  const [focus, setFocus] = useState("");
  const [touched, setTouched] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const otherMissing = category === "other" && !otherCategory.trim();
  const roleMissing = !role.trim();
  const focusMissing = !focus.trim();

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    setTouched(true);
    if (otherMissing || roleMissing || focusMissing || submitting) return;
    setSubmitting(true);
    try {
      const roleCategory = category === "other" ? otherCategory.trim() : category;
      await onSubmit({ role_category: roleCategory, custom_role: role.trim(), focus: focus.trim() });
      onClose();
    } catch (error) {
      const locked = error instanceof ApiError && error.status === 409;
      toast.error(locked ? t("step2.personas.addLocked") : t("step2.personas.addFailed"));
      if (locked) onClose();
      else setSubmitting(false);
    }
  }

  const close = submitting ? undefined : onClose;
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" onClick={close}>
      <form
        onSubmit={handleSubmit}
        noValidate
        className="flex max-h-[85vh] w-full max-w-lg flex-col overflow-hidden rounded-xl border border-primary/25 bg-card shadow-lg ring-1 ring-primary/10 duration-150 animate-in fade-in slide-in-from-bottom-1"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between gap-2.5 border-b border-primary/15 bg-accent/70 px-4 py-2.5">
          <span className="text-sm font-bold tracking-tight text-primary">{t("step2.personas.addTitle")}</span>
          <PopupCloseButton onClick={close ?? (() => {})} label={t("step2.personas.close")} />
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto p-4">
          <fieldset className="space-y-1.5" disabled={submitting}>
            <legend className="mb-1.5 text-[11px] uppercase tracking-widest text-muted-foreground">
              {t("step2.personas.category")}
            </legend>
            <div className="grid grid-cols-3 gap-2">
              {ROLE_CATEGORIES.map((value) => (
                <label
                  key={value}
                  className={cn(
                    "cursor-pointer rounded-lg border px-2 py-2 text-center text-xs font-medium transition-colors has-focus-visible:ring-3 has-focus-visible:ring-ring/50",
                    category === value ? "border-primary bg-primary/10 text-primary" : "border-border hover:bg-muted",
                  )}
                >
                  <input
                    type="radio"
                    name="role-category"
                    value={value}
                    checked={category === value}
                    onChange={() => setCategory(value)}
                    className="sr-only"
                  />
                  {value === "other" ? t("step2.personas.categoryOther") : roleLabel(value)}
                </label>
              ))}
            </div>
            {category === "other" && (
              <>
                <Input
                  aria-label={t("step2.personas.categoryOther")}
                  value={otherCategory}
                  maxLength={60}
                  autoFocus
                  placeholder={t("step2.personas.categoryOtherPlaceholder")}
                  aria-invalid={touched && otherMissing}
                  onChange={(e) => setOtherCategory(e.target.value)}
                />
                {touched && otherMissing && <p className="text-xs text-destructive">{t("step2.personas.required")}</p>}
              </>
            )}
            <p className="text-xs text-muted-foreground">{t("step2.personas.categoryHint")}</p>
          </fieldset>

          <div className="space-y-1.5">
            <label htmlFor="custom-role" className="text-[11px] uppercase tracking-widest text-muted-foreground">
              {t("step2.personas.roleName")}
            </label>
            <Input
              id="custom-role"
              value={role}
              maxLength={80}
              disabled={submitting}
              placeholder={t("step2.personas.roleNamePlaceholder")}
              aria-invalid={touched && roleMissing}
              onChange={(e) => setRole(e.target.value)}
            />
            {touched && roleMissing && <p className="text-xs text-destructive">{t("step2.personas.required")}</p>}
          </div>

          <div className="space-y-1.5">
            <label htmlFor="custom-focus" className="text-[11px] uppercase tracking-widest text-muted-foreground">
              {t("step2.personas.focus")}
            </label>
            <Textarea
              id="custom-focus"
              value={focus}
              maxLength={500}
              disabled={submitting}
              placeholder={t("step2.personas.focusPlaceholder")}
              aria-invalid={touched && focusMissing}
              onChange={(e) => setFocus(e.target.value)}
              className="min-h-24 text-sm"
            />
            {touched && focusMissing && <p className="text-xs text-destructive">{t("step2.personas.required")}</p>}
          </div>
        </div>

        <div className="flex items-center justify-end gap-2 border-t border-border px-4 py-3">
          <Button type="button" variant="outline" onClick={onClose} disabled={submitting}>
            {t("step2.personas.cancel")}
          </Button>
          <Button type="submit" disabled={submitting} className="bg-primary text-primary-foreground">
            {submitting ? <Loader2Icon className="animate-spin" /> : <PlusIcon />}
            {submitting ? t("step2.personas.generating") : t("step2.personas.generate")}
          </Button>
        </div>
      </form>
    </div>
  );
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
      <span className="text-xs">{label}</span>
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
    "inline-flex max-w-[60%] shrink-0 items-center gap-1.5 rounded-md border px-2 py-0.5 font-mono text-[10px] font-semibold tracking-wide uppercase";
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
      <Loader2Icon className="size-3 shrink-0 animate-spin" aria-hidden />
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
              "inline-block rounded-full px-2 py-0.5 text-[11px]",
              style.chip,
            )}
          >
            {profile.custom_role ?? roleLabel(profile.role)}
          </span>
        </div>
      </div>
      <p className="line-clamp-3 min-h-[3rem] text-sm text-muted-foreground">
        {loading ? "" : profile.bio || profile.persona || ""}
      </p>
      {!loading && (
        <span className="mt-auto text-xs text-primary opacity-0 transition-opacity group-hover:opacity-100">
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
            <KindBadge primary>{profile.custom_role ?? roleLabel(profile.role)}</KindBadge>
            <span className="truncate text-sm font-bold tracking-tight text-primary">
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
          {profile.focus && (
            <div>
              <DetailLabel>{t("step2.personas.focus")}</DetailLabel>
              <p className="text-xs leading-relaxed text-foreground/85">
                {profile.focus} · {profile.role_category && profile.role_category !== profile.role
                  ? `${roleLabel(profile.role_category)} (${roleLabel(profile.role)})`
                  : roleLabel(profile.role)}
              </p>
            </div>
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
                    className="rounded-full border border-primary/25 bg-accent/70 px-2.5 py-0.5 text-[11px] font-medium text-accent-foreground"
                  >
                    {ACTION_LABEL_KEY[a as SrsActionType] ? t(ACTION_LABEL_KEY[a as SrsActionType]) : a}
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
