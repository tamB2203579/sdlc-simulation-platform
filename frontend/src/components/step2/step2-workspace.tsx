"use client";

/**
 * Step 2 workspace — Setup & Review (S2-05).
 *
 * On mount it creates a simulation for the project, kicks off async preparation
 * (persona personalization + config generation), and polls realtime endpoints
 * until the session is `ready`. It then renders five zones:
 *   1. Instance   — session id / status
 *   2. Personas   — the 3 agent cards (+ detail modal)
 *   3. Seed script— editable round-0 requirement posts + narrative/topics
 *   4. Estimate   — editable max rounds + estimated duration
 *   5. Proceed    — save edits and advance to Step 3 (runner lands in S2-09)
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { toast } from "sonner";
import {
  UsersIcon,
  FileTextIcon,
  SlidersHorizontalIcon,
  ClockIcon,
  PlayIcon,
  SaveIcon,
  XIcon,
  Loader2Icon,
  SparklesIcon,
  HashIcon,
  FolderIcon,
  ActivityIcon,
} from "lucide-react";

import { ApiError } from "@/api/client";
import {
  createSimulation,
  prepareSimulation,
  getProfilesRealtime,
  getConfigRealtime,
  updateConfig,
  type AgentProfile,
  type SimulationConfig,
  type SimulationStatus,
} from "@/api/simulation";
import { SiteHeader } from "@/components/common/site-header";
import { Card } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Separator } from "@/components/ui/separator";
import { Progress } from "@/components/ui/progress";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
const MIN_PER_ROUND = 5;
const MAX_PER_ROUND = 10;
// Allowed round bounds — mirrors backend SIMULATION_MIN/MAX_ROUNDS.
const ALLOWED_MIN_ROUNDS = 5;
const ALLOWED_MAX_ROUNDS = 20;

type Phase = "creating" | "preparing" | "ready" | "failed";

interface Draft {
  maxRounds: number;
  narrative: string;
  hotTopics: string;
  posts: { post_id: string; content: string; poster_agent_id: number }[];
}

const errorMessage = (error: unknown, fallback: string) =>
  error instanceof ApiError ? error.message : fallback;

function statusToPhase(status: SimulationStatus): Phase {
  if (status === "failed") return "failed";
  if (status === "ready" || status === "running" || status === "completed")
    return "ready";
  return "preparing";
}

export function Step2Workspace({ projectId }: { projectId: string }) {
  const router = useRouter();
  const { t } = useT();

  const [simId, setSimId] = useState<string | null>(null);
  const [phase, setPhase] = useState<Phase>("creating");
  const [stage, setStage] = useState<string | null>(null);
  const [profiles, setProfiles] = useState<AgentProfile[]>([]);
  const [config, setConfig] = useState<SimulationConfig | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [selected, setSelected] = useState<AgentProfile | null>(null);
  const [saving, setSaving] = useState(false);
  const [errorText, setErrorText] = useState<string | null>(null);

  const initRef = useRef(false);
  const mountedRef = useRef(true);
  const draftInitRef = useRef(false);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  // Seed the editable draft from the generated config, once.
  useEffect(() => {
    if (draftInitRef.current || !config) return;
    draftInitRef.current = true;
    setDraft({
      maxRounds: config.round_config?.max_rounds ?? 10,
      narrative: config.event_config?.narrative_direction ?? "",
      hotTopics: (config.event_config?.hot_topics ?? []).join(", "),
      posts: (config.event_config?.initial_posts ?? []).map((p) => ({
        post_id: p.post_id,
        content: p.content,
        poster_agent_id: p.poster_agent_id,
      })),
    });
  }, [config]);

  const poll = useCallback(async (id: string) => {
    for (;;) {
      if (!mountedRef.current) return;
      const [pr, cr] = await Promise.allSettled([
        getProfilesRealtime(id),
        getConfigRealtime(id),
      ]);
      if (!mountedRef.current) return;

      let status: SimulationStatus | null = null;
      if (pr.status === "fulfilled") {
        setProfiles(pr.value.profiles);
        setStage(pr.value.generation_stage);
        status = pr.value.status;
      }
      if (cr.status === "fulfilled") {
        if (cr.value.config) setConfig(cr.value.config);
        status = cr.value.status;
        if (cr.value.error) setErrorText(cr.value.error);
      }

      if (status === "failed") {
        setPhase("failed");
        return;
      }
      if (status && statusToPhase(status) === "ready") {
        setPhase("ready");
        return;
      }
      await sleep(1300);
    }
  }, []);

  // One-time: create the session and start preparation.
  useEffect(() => {
    if (initRef.current) return;
    initRef.current = true;

    (async () => {
      try {
        const sim = await createSimulation(projectId);
        if (!mountedRef.current) return;
        setSimId(sim.simulation_id);
        setPhase("preparing");
        await prepareSimulation(sim.simulation_id);
        await poll(sim.simulation_id);
      } catch (error) {
        if (!mountedRef.current) return;
        setPhase("failed");
        const msg = errorMessage(error, t("step2.toast.prepareFailed"));
        setErrorText(msg);
        toast.error(msg);
      }
    })();
  }, [poll, projectId, t]);

  const isReady = phase === "ready";

  const saveDraft = useCallback(async () => {
    if (!simId || !draft) return null;
    const topics = draft.hotTopics
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    const updated = await updateConfig(simId, {
      round_config: { max_rounds: draft.maxRounds },
      event_config: {
        narrative_direction: draft.narrative,
        hot_topics: topics,
        initial_posts: (config?.event_config?.initial_posts ?? []).map((p) => {
          const edit = draft.posts.find((d) => d.post_id === p.post_id);
          return edit ? { ...p, content: edit.content } : p;
        }),
      },
    });
    setConfig(updated);
    return updated;
  }, [config, draft, simId]);

  const handleSave = useCallback(async () => {
    setSaving(true);
    try {
      await saveDraft();
      toast.success(t("step2.toast.saved"));
    } catch (error) {
      toast.error(errorMessage(error, t("step2.toast.saveFailed")));
    } finally {
      setSaving(false);
    }
  }, [saveDraft, t]);

  const handleStart = useCallback(async () => {
    setSaving(true);
    try {
      await saveDraft();
      // Step 3 runner + POST /api/simulation/start land in S2-09 (pending).
      toast.info(t("step2.toast.startPending"));
    } catch (error) {
      toast.error(errorMessage(error, t("step2.toast.saveFailed")));
    } finally {
      setSaving(false);
    }
  }, [saveDraft, t]);

  const rounds = draft?.maxRounds ?? config?.round_config?.max_rounds ?? 0;

  return (
    <div className="bg-app-surface flex min-h-dvh flex-col">
      <SiteHeader />
      <main className="mx-auto w-full max-w-5xl flex-1 px-4 py-8 sm:px-6">
        {/* Header */}
        <div className="mb-8 flex flex-wrap items-end justify-between gap-3">
          <div className="space-y-2">
            <span className="inline-flex items-center gap-1.5 rounded-full border border-border bg-card/70 px-3 py-1 font-mono text-xs text-muted-foreground backdrop-blur">
              <SparklesIcon className="size-3.5 text-brand-secondary" />
              {t("step2.eyebrow")}
            </span>
            <h1 className="font-heading text-3xl font-extrabold tracking-tight">
              <span className="text-gradient-brand">{t("step2.title")}</span>
            </h1>
            <p className="text-sm text-muted-foreground">{t("step2.subtitle")}</p>
          </div>
          <PhaseBadge phase={phase} stage={stage} t={t} />
        </div>

        {phase === "failed" && (
          <Card className="mb-6 border-destructive/40 bg-destructive/5 p-4 text-sm text-destructive">
            {errorText || t("step2.toast.prepareFailed")}
          </Card>
        )}

        {/* Zone 1 — Instance */}
        <div className="mb-8 grid gap-4 sm:grid-cols-3">
          <InstanceTile icon={<HashIcon className="size-4" />} label={t("step2.instance.session")}>
            <code className="text-foreground">{simId ?? "…"}</code>
          </InstanceTile>
          <InstanceTile icon={<FolderIcon className="size-4" />} label={t("step2.instance.project")}>
            <code className="text-foreground">{projectId}</code>
          </InstanceTile>
          <InstanceTile icon={<ActivityIcon className="size-4" />} label={t("step2.instance.status")}>
            <span
              className={cn(
                "font-semibold",
                phase === "ready" && "text-brand-tertiary",
                phase === "failed" && "text-destructive",
                (phase === "creating" || phase === "preparing") && "text-brand-secondary",
              )}
            >
              {phase}
            </span>
          </InstanceTile>
        </div>

        {/* Zone 2 — Personas */}
        <SectionTitle icon={<UsersIcon className="size-4 text-brand-secondary" />}>
          {t("step2.personas.title")}
        </SectionTitle>
        <div className="mb-6 grid gap-4 sm:grid-cols-3">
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

        {/* Zone 3 — Seed script */}
        <SectionTitle icon={<FileTextIcon className="size-4 text-brand-secondary" />}>
          {t("step2.seed.title")}
        </SectionTitle>
        <Card className="mb-6 flex flex-col gap-4 p-5">
          {!draft ? (
            <SkeletonLines />
          ) : (
            <>
              {draft.posts.length === 0 && (
                <p className="text-sm text-muted-foreground">
                  {t("step2.seed.empty")}
                </p>
              )}
              {draft.posts.map((post, i) => (
                <div key={post.post_id} className="space-y-1">
                  <label className="font-mono text-xs uppercase tracking-widest text-muted-foreground">
                    {t("step2.seed.post", { n: i + 1 })}
                  </label>
                  <Textarea
                    value={post.content}
                    disabled={!isReady}
                    onChange={(e) =>
                      setDraft((d) =>
                        d
                          ? {
                              ...d,
                              posts: d.posts.map((x) =>
                                x.post_id === post.post_id
                                  ? { ...x, content: e.target.value }
                                  : x,
                              ),
                            }
                          : d,
                      )
                    }
                    className="min-h-20 resize-y bg-muted/40 font-mono text-sm"
                  />
                </div>
              ))}
              <Separator />
              <div className="space-y-1">
                <label className="font-mono text-xs uppercase tracking-widest text-muted-foreground">
                  {t("step2.seed.narrative")}
                </label>
                <Textarea
                  value={draft.narrative}
                  disabled={!isReady}
                  onChange={(e) =>
                    setDraft((d) => (d ? { ...d, narrative: e.target.value } : d))
                  }
                  className="min-h-16 resize-y bg-muted/40 text-sm"
                />
              </div>
              <div className="space-y-1">
                <label className="font-mono text-xs uppercase tracking-widest text-muted-foreground">
                  {t("step2.seed.topics")}
                </label>
                <Input
                  value={draft.hotTopics}
                  disabled={!isReady}
                  placeholder="a, b, c"
                  onChange={(e) =>
                    setDraft((d) => (d ? { ...d, hotTopics: e.target.value } : d))
                  }
                  className="bg-muted/40 text-sm"
                />
              </div>
            </>
          )}
        </Card>

        {/* Zone 4 — Estimate */}
        <SectionTitle
          icon={<SlidersHorizontalIcon className="size-4 text-brand-secondary" />}
        >
          {t("step2.estimate.title")}
        </SectionTitle>
        <Card className="mb-8 p-5">
          <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex items-center gap-4">
              <span className="flex size-10 shrink-0 items-center justify-center rounded-lg bg-brand-secondary/10 text-brand-secondary">
                <SlidersHorizontalIcon className="size-5" />
              </span>
              <div className="space-y-1">
                <label className="font-mono text-xs uppercase tracking-widest text-muted-foreground">
                  {t("step2.estimate.rounds")}
                </label>
                <div className="flex items-center gap-2">
                  <Input
                    type="number"
                    min={ALLOWED_MIN_ROUNDS}
                    max={ALLOWED_MAX_ROUNDS}
                    value={rounds || ""}
                    disabled={!isReady || !draft}
                    onChange={(e) =>
                      setDraft((d) =>
                        d ? { ...d, maxRounds: Number(e.target.value) || 0 } : d,
                      )
                    }
                    className="w-24 bg-muted/40 font-mono text-sm"
                  />
                  <span className="text-xs text-muted-foreground">
                    {t("step2.estimate.allowed", {
                      min: ALLOWED_MIN_ROUNDS,
                      max: ALLOWED_MAX_ROUNDS,
                    })}
                  </span>
                </div>
              </div>
            </div>
            <div className="flex items-center gap-3 rounded-xl border border-brand-secondary/20 bg-brand-secondary/5 px-4 py-3">
              <ClockIcon className="size-5 text-brand-secondary" />
              <div>
                <p className="font-mono text-[11px] uppercase tracking-widest text-muted-foreground">
                  {t("step2.estimate.durationLabel")}
                </p>
                <p className="font-heading text-lg font-bold text-foreground">
                  {t("step2.estimate.duration", {
                    min: rounds * MIN_PER_ROUND,
                    max: rounds * MAX_PER_ROUND,
                  })}
                </p>
              </div>
            </div>
          </div>
        </Card>

        {/* Zone 5 — Actions */}
        <div className="flex flex-wrap justify-end gap-3">
          <Button
            type="button"
            variant="outline"
            disabled={!isReady || saving || !draft}
            onClick={handleSave}
          >
            <SaveIcon className="size-4" />
            {t("step2.actions.save")}
          </Button>
          <Button
            type="button"
            disabled={!isReady || saving}
            onClick={handleStart}
            className="bg-gradient-brand text-white"
          >
            {saving ? (
              <Loader2Icon className="size-4 animate-spin" />
            ) : (
              <PlayIcon className="size-4" />
            )}
            {t("step2.actions.start")}
          </Button>
        </div>
      </main>

      {selected && (
        <PersonaModal
          profile={selected}
          onClose={() => setSelected(null)}
          t={t}
        />
      )}
    </div>
  );
}

/* ----------------------------- small helpers ----------------------------- */

function InstanceTile({
  icon,
  label,
  children,
}: {
  icon: React.ReactNode;
  label: string;
  children: React.ReactNode;
}) {
  return (
    <Card className="flex items-center gap-3 p-4">
      <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-brand-secondary/10 text-brand-secondary">
        {icon}
      </span>
      <div className="min-w-0">
        <p className="font-mono text-[11px] uppercase tracking-widest text-muted-foreground">
          {label}
        </p>
        <div className="truncate font-mono text-sm">{children}</div>
      </div>
    </Card>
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

function SectionTitle({
  icon,
  children,
}: {
  icon: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <div className="mb-3 flex items-center gap-2">
      {icon}
      <h2 className="font-heading text-base font-bold text-foreground">
        {children}
      </h2>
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
  if (phase === "ready") {
    return (
      <Badge className="gap-1.5 bg-brand-tertiary/15 text-brand-tertiary">
        <span className="size-1.5 rounded-full bg-brand-tertiary" />
        <span className="font-mono text-xs">{t("step2.phase.ready")}</span>
      </Badge>
    );
  }
  if (phase === "failed") {
    return (
      <Badge className="gap-1.5 bg-destructive/15 text-destructive">
        <span className="font-mono text-xs">{t("step2.phase.failed")}</span>
      </Badge>
    );
  }
  const label =
    stage === "generating_config"
      ? t("step2.phase.generatingConfig")
      : t("step2.phase.generatingProfiles");
  return (
    <Badge className="gap-1.5 bg-brand-secondary/15 text-brand-secondary">
      <Loader2Icon className="size-3 animate-spin" />
      <span className="font-mono text-xs">{label}</span>
    </Badge>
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
            {profile.role}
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
      <Card
        className="max-h-[80vh] w-full max-w-lg overflow-y-auto p-6"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="mb-3 flex items-start justify-between gap-4">
          <div>
            <Badge variant="secondary" className="mb-1 font-mono text-xs">
              {profile.role}
            </Badge>
            <h3 className="font-heading text-lg font-bold">{profile.name}</h3>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close"
            className="rounded-md p-1 text-muted-foreground hover:bg-accent hover:text-foreground"
          >
            <XIcon className="size-4" />
          </button>
        </div>
        {profile.bio && (
          <p className="mb-3 text-sm text-muted-foreground">{profile.bio}</p>
        )}
        {profile.persona && (
          <ModalBlock title={t("step2.personas.persona")}>
            {profile.persona}
          </ModalBlock>
        )}
        {profile.goals && profile.goals.length > 0 && (
          <ModalBlock title={t("step2.personas.goals")}>
            <ul className="list-disc space-y-1 pl-4">
              {profile.goals.map((g, i) => (
                <li key={i}>{g}</li>
              ))}
            </ul>
          </ModalBlock>
        )}
        {profile.preferred_actions && profile.preferred_actions.length > 0 && (
          <ModalBlock title={t("step2.personas.actions")}>
            <div className="flex flex-wrap gap-1.5">
              {profile.preferred_actions.map((a) => (
                <Badge key={a} variant="secondary" className="font-mono text-xs">
                  {a}
                </Badge>
              ))}
            </div>
          </ModalBlock>
        )}
      </Card>
    </div>
  );
}

function ModalBlock({
  title,
  children,
}: {
  title: string;
  children: React.ReactNode;
}) {
  return (
    <div className="mb-3">
      <p className="mb-1 font-mono text-xs uppercase tracking-widest text-muted-foreground">
        {title}
      </p>
      <div className="text-sm text-foreground">{children}</div>
    </div>
  );
}

function SkeletonLines() {
  return (
    <div className="space-y-2">
      <Progress value={40} className="h-1" />
      <div className="h-16 animate-pulse rounded-md bg-muted/60" />
    </div>
  );
}

function placeholders(): AgentProfile[] {
  return [
    { agent_id: 0, role: "Customer", name: "…" },
    { agent_id: 1, role: "BA", name: "…" },
    { agent_id: 2, role: "Domain Expert", name: "…" },
  ];
}
