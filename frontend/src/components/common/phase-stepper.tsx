"use client";

/**
 * Shared numbered step card used by every workflow step (knowledge
 * base, environment setup). Each step renders its cards directly on the
 * workspace background; the phase eyebrow, title and status badge live in the
 * workspace top bar, not here.
 *
 * Usage:
 *   <div className="space-y-4">
 *     <PhaseStepCard index="01" titleKey="…" descriptionKey="…" status="ready">
 *       …
 *     </PhaseStepCard>
 *   </div>
 */

import type { ReactNode } from "react";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

/** Status of a single phase step, driving its badge + styling. */
export type PhaseStepStatus =
  | "completed"
  | "in_progress"
  | "ready"
  | "pending"
  | "failed";

interface PhaseStepCardProps {
  /** Two-digit ordinal shown before the title, e.g. "01". */
  index: string;
  /** i18n key for the step title. */
  titleKey: string;
  /** i18n key for the step description. */
  descriptionKey: string;
  status: PhaseStepStatus;
  /** Replaces the default status pill (e.g. a live progress readout). */
  badge?: ReactNode;
  children: ReactNode;
  className?: string;
}

/** A single numbered step card: index + title + status badge, then content. */
export function PhaseStepCard({
  index,
  titleKey,
  descriptionKey,
  status,
  badge,
  children,
  className,
}: PhaseStepCardProps) {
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
          {index}
        </span>
        <h3 className="flex-1 font-heading text-base font-semibold">
          {t(titleKey)}
        </h3>
        {badge ?? <PhaseStatusBadge status={status} />}
      </div>
      <p className="mt-1.5 text-sm text-muted-foreground">
        {t(descriptionKey)}
      </p>
      {children && <div className="mt-3.5 space-y-3">{children}</div>}
    </article>
  );
}

/** Color is paired with text so meaning is never color-only. */
const STATUS_STYLES: Record<PhaseStepStatus, string> = {
  completed: "border-chart-3/40 bg-chart-3/10 text-chart-3",
  in_progress:
    "border-amber-400/50 bg-amber-400/10 text-amber-600 dark:text-amber-400",
  ready: "border-primary/40 bg-primary/10 text-primary",
  pending: "border-border bg-muted text-muted-foreground",
  failed: "border-destructive/40 bg-destructive/10 text-destructive",
};

/** Plain (pill-less) variant: colored text + leading dot, for the top bar. */
const STATUS_TEXT: Record<PhaseStepStatus, string> = {
  completed: "text-chart-3",
  in_progress: "text-amber-600 dark:text-amber-400",
  ready: "text-primary",
  pending: "text-muted-foreground",
  failed: "text-destructive",
};

const STATUS_DOT: Record<PhaseStepStatus, string> = {
  completed: "bg-chart-3",
  in_progress: "bg-amber-400",
  ready: "bg-primary",
  pending: "bg-muted-foreground",
  failed: "bg-destructive",
};

/**
 * Color-coded step status. A pill on the step cards; with `plain`, bare text
 * with a leading status dot for the workspace top bar.
 */
export function PhaseStatusBadge({
  status,
  plain = false,
  label,
}: {
  status: PhaseStepStatus;
  plain?: boolean;
  /** Overrides the default status text, keeping the status colours. */
  label?: string;
}) {
  const { t } = useT();
  if (plain) {
    return (
      <span
        className={cn(
          "inline-flex shrink-0 items-center gap-1.5 font-mono text-[10px] font-semibold tracking-wide uppercase",
          STATUS_TEXT[status],
        )}
      >
        <span className={cn("size-1.5 rounded-full", STATUS_DOT[status])} aria-hidden />
        {label ?? t(`phase.status.${status}`)}
      </span>
    );
  }
  return (
    <span
      className={cn(
        "inline-flex shrink-0 items-center rounded-md border px-2 py-0.5 font-mono text-[10px] font-semibold tracking-wide uppercase",
        STATUS_STYLES[status],
      )}
    >
      {label ?? t(`phase.status.${status}`)}
    </span>
  );
}

/**
 * Phase identity card: the eyebrow label, phase title and a status pill, in a
 * card that sits above the step cards in the workspace right panel.
 */
export function PhaseHeaderCard({
  label,
  title,
  badge,
  className,
}: {
  label: string;
  title: string;
  badge?: ReactNode;
  className?: string;
}) {
  return (
    <section
      className={cn(
        "flex items-center justify-between gap-3 rounded-xl bg-card p-4 ring-1 ring-foreground/10",
        className,
      )}
    >
      <div className="min-w-0">
        <p className="font-mono text-[11px] font-semibold tracking-widest text-primary">
          {label}
        </p>
        <h1 className="mt-1 font-heading text-xl font-bold tracking-tight">
          {title}
        </h1>
      </div>
      {badge}
    </section>
  );
}
