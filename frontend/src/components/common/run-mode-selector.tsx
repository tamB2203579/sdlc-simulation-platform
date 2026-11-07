"use client";

/**
 * Pipeline run-mode selector (S4-09): lets a project choose how far the pipeline advances on its own —
 * auto (run to Step 5), step (stop after each step), or hybrid (stop at the ontology and the final SRS).
 * It reads and writes the project's `run_mode` via the backend; the per-step pause/continue behaviour is
 * wired into the step flow separately.
 */

import { useEffect, useState } from "react";

import { getRunMode, setRunMode, type RunMode } from "@/api/projects";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

const MODES: RunMode[] = ["auto", "step", "hybrid"];

export function RunModeSelector({
  projectId,
  className,
}: {
  projectId: string;
  className?: string;
}) {
  const { t } = useT();
  const [mode, setMode] = useState<RunMode | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!projectId) return;
    let active = true;
    getRunMode(projectId)
      .then((state) => {
        if (active) setMode(state.run_mode);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [projectId]);

  const choose = async (next: RunMode) => {
    if (next === mode || busy) return;
    const previous = mode;
    setMode(next); // optimistic
    setBusy(true);
    try {
      await setRunMode(projectId, next);
    } catch {
      setMode(previous); // revert on failure
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className={className}>
      <label className="font-mono text-[11px] uppercase tracking-widest text-muted-foreground">
        {t("runMode.label")}
      </label>
      <div role="group" aria-label={t("runMode.label")} className="mt-1.5 flex gap-1.5">
        {MODES.map((m) => (
          <button
            key={m}
            type="button"
            onClick={() => choose(m)}
            disabled={busy}
            aria-pressed={mode === m}
            className={cn(
              "flex-1 cursor-pointer rounded-lg border px-2.5 py-1.5 text-xs font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-60",
              mode === m
                ? "border-primary/40 bg-primary/10 text-primary"
                : "border-border text-muted-foreground hover:bg-muted/50",
            )}
          >
            {t(`runMode.${m}`)}
          </button>
        ))}
      </div>
      {mode ? <p className="mt-1 text-[11px] text-muted-foreground">{t(`runMode.hint.${mode}`)}</p> : null}
    </div>
  );
}
