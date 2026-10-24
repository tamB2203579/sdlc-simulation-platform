"use client";

/**
 * Step 2 workspace — Setup & Review (S2-05).
 *
 * Split layout (like Step 1): the prior knowledge graph on the left, the step
 * content on the right. On mount it loads the project graph, creates a
 * simulation, kicks off async preparation (persona personalization + config),
 * and polls realtime endpoints until the session is `ready`.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { toast } from "sonner";
import {
  UsersIcon,
  FileTextIcon,
  SlidersHorizontalIcon,
  ClockIcon,
  PlayIcon,
  ArrowLeftIcon,
  XIcon,
  Loader2Icon,
} from "lucide-react";

import { ApiError } from "@/api/client";
import {
  createSimulation,
  prepareSimulation,
  getProfilesRealtime,
  getConfigRealtime,
  updateConfig,
  startSimulation,
  type AgentProfile,
  type SimulationConfig,
  type SimulationStatus,
} from "@/api/simulation";
import { getProject } from "@/api/projects";
import { getGraphData } from "@/api/graph";
import { GraphPanel, colorForType, type GraphData } from "@/components/graph";
import {
  WorkspaceTopbar,
  type WorkspaceView,
} from "@/components/common/workspace-topbar";
import {
  SystemDashboard,
  type LogLine,
} from "@/components/common/system-dashboard";
import { entityTypeNames, mapGraphData } from "@/lib/step1-data";
import type { Project } from "@/lib/types";
import { Card } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { Progress } from "@/components/ui/progress";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

const EMPTY_GRAPH: GraphData = { nodes: [], links: [] };
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
// Rough wall-clock estimate: one meeting round takes about this many minutes.
const MINUTES_PER_ROUND = 5;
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
  const { t } = useT();
  const router = useRouter();

  const [simId, setSimId] = useState<string | null>(null);
  const [phase, setPhase] = useState<Phase>("creating");
  const [stage, setStage] = useState<string | null>(null);
  const [profiles, setProfiles] = useState<AgentProfile[]>([]);
  const [config, setConfig] = useState<SimulationConfig | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [selected, setSelected] = useState<AgentProfile | null>(null);
  const [saving, setSaving] = useState(false);
  const [errorText, setErrorText] = useState<string | null>(null);
  const [logs, setLogs] = useState<LogLine[]>([]);

  // Graph (left panel) state.
  const [project, setProject] = useState<Project | null>(null);
  const [graphData, setGraphData] = useState<GraphData | null>(null);
  const [view, setView] = useState<WorkspaceView>("split");

  // Draggable split: graph width as a % of the track (split view only).
  const [splitPct, setSplitPct] = useState(60);
  const [dragging, setDragging] = useState(false);
  const trackRef = useRef<HTMLDivElement>(null);
  const draggingRef = useRef(false);

  const initRef = useRef(false);
  const mountedRef = useRef(true);
  const draftInitRef = useRef(false);
  const lastStageRef = useRef<string | null>(null);
  const lastCountRef = useRef(0);

  const appendLog = useCallback((level: LogLine["level"], message: string) => {
    setLogs((prev) => [
      ...prev,
      {
        id: `l${prev.length + 1}`,
        time: new Date().toLocaleTimeString("en-GB", { hour12: false }),
        level,
        message,
      },
    ]);
  }, []);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  // Load the project + its prior knowledge graph for the left panel.
  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const p = await getProject(projectId);
        if (active) setProject(p);
      } catch {
        /* ignore — graph panel shows an empty hint */
      }
      try {
        const g = await getGraphData(projectId);
        if (active) setGraphData(mapGraphData(g));
      } catch {
        if (active) setGraphData(EMPTY_GRAPH);
      }
    })();
    return () => {
      active = false;
    };
  }, [projectId]);

  const entityTypes = useMemo(() => entityTypeNames(project), [project]);
  const colorFn = useMemo(() => colorForType(entityTypes), [entityTypes]);

  const refreshGraph = useCallback(async () => {
    try {
      const g = await getGraphData(projectId);
      if (mountedRef.current) setGraphData(mapGraphData(g));
    } catch {
      /* ignore */
    }
  }, [projectId]);

  // Drag the divider to resize the graph vs. content split.
  const startResize = useCallback((e: React.PointerEvent) => {
    e.preventDefault();
    draggingRef.current = true;
    setDragging(true);
  }, []);

  useEffect(() => {
    const onMove = (e: PointerEvent) => {
      if (!draggingRef.current || !trackRef.current) return;
      const rect = trackRef.current.getBoundingClientRect();
      const pct = ((e.clientX - rect.left) / rect.width) * 100;
      setSplitPct(Math.min(72, Math.max(32, pct)));
    };
    const onUp = () => {
      if (!draggingRef.current) return;
      draggingRef.current = false;
      setDragging(false);
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    return () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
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
        const count = pr.value.profiles.length;
        if (count > lastCountRef.current) {
          lastCountRef.current = count;
          appendLog("info", t("step2.log.personas", { n: count }));
        }
        const stg = pr.value.generation_stage;
        if (stg && stg !== lastStageRef.current) {
          lastStageRef.current = stg;
          if (stg === "generating_config") appendLog("info", t("step2.log.config"));
        }
      }
      if (cr.status === "fulfilled") {
        if (cr.value.config) setConfig(cr.value.config);
        status = cr.value.status;
        if (cr.value.error) setErrorText(cr.value.error);
      }

      if (status === "failed") {
        setPhase("failed");
        appendLog("warn", t("step2.log.failed"));
        return;
      }
      if (status && statusToPhase(status) === "ready") {
        setPhase("ready");
        appendLog("success", t("step2.log.ready"));
        return;
      }
      await sleep(1300);
    }
  }, [appendLog, t]);

  // One-time: create the session and start preparation.
  useEffect(() => {
    if (initRef.current) return;
    initRef.current = true;

    (async () => {
      try {
        appendLog("info", t("step2.log.creating"));
        const sim = await createSimulation(projectId);
        if (!mountedRef.current) return;
        setSimId(sim.simulation_id);
        setPhase("preparing");
        appendLog("info", t("step2.log.created", { id: sim.simulation_id }));
        appendLog("info", t("step2.log.preparing"));
        await prepareSimulation(sim.simulation_id);
        await poll(sim.simulation_id);
      } catch (error) {
        if (!mountedRef.current) return;
        setPhase("failed");
        const msg = errorMessage(error, t("step2.toast.prepareFailed"));
        setErrorText(msg);
        appendLog("warn", msg);
        toast.error(msg);
      }
    })();
  }, [appendLog, poll, projectId, t]);

  const isReady = phase === "ready";
  const rounds = draft?.maxRounds ?? config?.round_config?.max_rounds ?? 0;
  // The system's original estimate; the slider shows "(recommended)" while on it.
  const recommended = config?.round_config?.max_rounds ?? null;
  const topics = draft
    ? draft.hotTopics.split(",").map((s) => s.trim()).filter(Boolean)
    : [];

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

  const handleStart = useCallback(async () => {
    if (!simId) return;
    setSaving(true);
    try {
      // Persist edited seed script; the round count travels as the /start param.
      await saveDraft();
      appendLog("info", t("step2.log.starting"));
      await startSimulation(simId, rounds || undefined);
      toast.success(t("step2.toast.starting"));
      appendLog("success", t("step2.log.started"));
      // TODO(S2-10): router.push(`/project/${projectId}/step-3`) to watch the run.
    } catch (error) {
      const msg = errorMessage(error, t("step2.toast.startFailed"));
      toast.error(msg);
      appendLog("warn", msg);
    } finally {
      setSaving(false);
    }
  }, [appendLog, saveDraft, simId, rounds, t]);

  return (
    <div className="flex min-h-dvh flex-col overflow-x-hidden bg-background">
      <WorkspaceTopbar view={view} onViewChange={setView} />

      <main className="mx-auto w-full max-w-[1440px] flex-1 overflow-x-hidden p-5">
        <div
          ref={trackRef}
          style={{ ["--split" as string]: `${splitPct}%` } as React.CSSProperties}
          className={cn(
            "flex w-full flex-col transition-transform duration-500 ease-[cubic-bezier(0.16,1,0.3,1)] will-change-transform lg:flex-row lg:items-stretch",
            view === "workbench"
              ? "workspace-track-workbench"
              : "lg:translate-x-0",
          )}
        >
          {/* Left — prior knowledge graph */}
          <div
            aria-hidden={view === "workbench"}
            className={cn(
              "relative flex w-full shrink-0 flex-col ease-[cubic-bezier(0.16,1,0.3,1)] will-change-[width,opacity]",
              !dragging && "transition-all duration-500",
              view === "graph" && "opacity-100 lg:w-full",
              view === "split" && "opacity-100 lg:w-[calc(var(--split)_-_0.625rem)]",
              view === "workbench" &&
                "pointer-events-none hidden opacity-0 lg:block lg:w-[calc(60%-0.625rem)] lg:opacity-100",
            )}
          >
            <GraphPanel
              graph={graphData ?? EMPTY_GRAPH}
              legendTypes={entityTypes}
              colorForType={colorFn}
              onRefresh={refreshGraph}
              emptyHint={t("step2.graphHint")}
              loading={graphData === null}
              className="min-h-[640px] flex-1"
            />

            {/* Resize handle — sits in the gap, split view only */}
            {view === "split" && (
              <div
                role="separator"
                aria-orientation="vertical"
                onPointerDown={startResize}
                className="group/resize absolute -right-5 top-0 z-20 hidden h-full w-5 cursor-col-resize touch-none items-center justify-center lg:flex"
              >
                <span
                  className={cn(
                    "h-16 w-1 rounded-full transition-colors",
                    dragging
                      ? "bg-primary"
                      : "bg-border group-hover/resize:bg-primary",
                  )}
                />
              </div>
            )}
          </div>

          {/* Right — Step 2 content */}
          <div
            aria-hidden={view === "graph"}
            className={cn(
              "flex w-full shrink-0 flex-col ease-[cubic-bezier(0.16,1,0.3,1)] will-change-[width,opacity,margin]",
              !dragging && "transition-all duration-500",
              view === "graph" &&
                "pointer-events-none hidden opacity-0 lg:ml-5 lg:block lg:w-[calc(40%-0.625rem)] lg:opacity-100",
              view === "split" &&
                "mt-5 opacity-100 lg:mt-0 lg:ml-5 lg:w-[calc(100%_-_var(--split)_-_0.625rem)]",
              view === "workbench" && "mt-0 opacity-100 lg:ml-5 lg:w-full",
            )}
          >
            <div className="flex w-full flex-col gap-5 lg:h-full lg:min-h-0">
              <div className="flex flex-col lg:min-h-0 lg:flex-1 lg:overflow-y-auto lg:pr-1">
              {/* Header */}
              <div className="mb-5 flex items-start justify-between gap-3">
                <div>
                  <p className="flex items-center gap-2 font-mono text-[11px] font-semibold tracking-widest text-primary">
                    <span className="size-2 rounded-full bg-primary" aria-hidden />
                    {t("step2.eyebrow")}
                  </p>
                  <h1 className="mt-1 font-heading text-xl font-bold tracking-tight">
                    {t("step2.title")}
                  </h1>
                  <p className="mt-1 text-sm text-muted-foreground">
                    {t("step2.subtitle")}
                  </p>
                </div>
                <PhaseBadge phase={phase} stage={stage} t={t} />
              </div>

              {phase === "failed" && (
                <Card className="mb-6 border-destructive/40 bg-destructive/5 p-4 text-sm text-destructive">
                  {errorText || t("step2.toast.prepareFailed")}
                </Card>
              )}

              {/* Instance (compact) */}
              <p className="mb-6 font-mono text-xs text-muted-foreground">
                {t("step2.instance.session")}:{" "}
                <span className="text-foreground">{simId ?? "…"}</span>
                <span className="mx-2 opacity-40">·</span>
                {t("step2.instance.project")}:{" "}
                <span className="text-foreground">{projectId}</span>
              </p>

              {/* Personas */}
              <SectionTitle icon={<UsersIcon className="size-4 text-primary" />}>
                {t("step2.personas.title")}
              </SectionTitle>
              <div className="mb-6 grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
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

              {/* Seed script */}
              <SectionTitle icon={<FileTextIcon className="size-4 text-primary" />}>
                {t("step2.seed.title")}
              </SectionTitle>
              <Card className="mb-6 flex flex-col gap-4 p-5">
                {!draft ? (
                  <SkeletonLines />
                ) : (
                  <>
                    <div className="space-y-1">
                      <label className="font-mono text-xs uppercase tracking-widest text-muted-foreground">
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
                      <label className="font-mono text-xs uppercase tracking-widest text-muted-foreground">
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
              </Card>

              {/* Estimate */}
              <SectionTitle
                icon={<SlidersHorizontalIcon className="size-4 text-primary" />}
              >
                {t("step2.estimate.title")}
              </SectionTitle>
              <Card className="mb-6 space-y-2.5 p-4">
                <div className="flex items-end justify-between">
                  <div className="space-y-1">
                    <label className="font-mono text-xs uppercase tracking-widest text-muted-foreground">
                      {t("step2.estimate.rounds")}
                    </label>
                    <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
                      <ClockIcon className="size-3.5" />
                      <span className="font-medium text-foreground">
                        {t("step2.estimate.duration", {
                          minutes: rounds * MINUTES_PER_ROUND,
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
                      d ? { ...d, maxRounds: Number(e.target.value) } : d,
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
              </Card>

              {/* Navigation: back to Step 1 · start / proceed */}
              <div className="flex items-center gap-3">
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => router.push(`/project/${projectId}`)}
                  className="h-11 flex-1 justify-center"
                >
                  <ArrowLeftIcon className="size-4" />
                  {t("step2.actions.back")}
                </Button>
                <Button
                  type="button"
                  disabled={!isReady || saving}
                  onClick={handleStart}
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
              </div>

              <SystemDashboard
                logs={logs}
                onClear={() => setLogs([])}
                className="lg:shrink-0"
              />
            </div>
          </div>
        </div>
      </main>

      {selected && (
        <PersonaModal profile={selected} onClose={() => setSelected(null)} t={t} />
      )}
    </div>
  );
}

/* ----------------------------- small helpers ----------------------------- */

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
      <h2 className="font-heading text-base font-semibold text-foreground">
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
      <Card
        className="max-h-[80vh] w-full max-w-lg overflow-y-auto p-6"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="mb-3 flex items-start justify-between gap-4">
          <div>
            <Badge variant="secondary" className="mb-1 font-mono text-xs">
              {roleLabel(profile.role)}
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
