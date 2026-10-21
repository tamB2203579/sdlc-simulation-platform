"use client";

/**
 * Building blocks shared by the brand-styled detail popups (graph node/edge
 * details, ontology type details): the kind badge, close button, dotted
 * section label, and source → target connection pill.
 */

import { ArrowRight, X } from "lucide-react";
import { cn } from "@/lib/utils";

/** Kind pill: gradient for primary items (entities/nodes), outlined for relations. */
export function KindBadge({
  primary,
  children,
}: {
  primary: boolean;
  children: React.ReactNode;
}) {
  return (
    <span
      className={cn(
        "shrink-0 rounded-md px-2 py-0.5 font-mono text-[10px] font-semibold tracking-wider uppercase shadow-2xs",
        primary
          ? "bg-gradient-brand text-primary-foreground"
          : "border border-brand-secondary/40 bg-brand-secondary/15 text-primary",
      )}
    >
      {children}
    </span>
  );
}

/** Small icon button that closes a popup. */
export function PopupCloseButton({
  onClick,
  label,
}: {
  onClick: () => void;
  label: string;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label={label}
      className="inline-flex size-6 shrink-0 cursor-pointer items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-primary/10 hover:text-primary"
    >
      <X className="size-3.5" aria-hidden />
    </button>
  );
}

/** Uppercase mono section heading with a colored dot. */
export function DetailLabel({
  tone = "secondary",
  className,
  children,
}: {
  tone?: "secondary" | "tertiary";
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <span
      className={cn(
        "mb-2 flex items-center gap-1.5 font-mono text-[10px] font-semibold tracking-widest text-primary uppercase",
        className,
      )}
    >
      <span
        className={cn(
          "size-1.5 rounded-full",
          tone === "secondary" ? "bg-brand-secondary" : "bg-chart-3",
        )}
        aria-hidden
      />
      {children}
    </span>
  );
}

/** "source → target" pill describing one relationship endpoint pair. */
export function ConnectionPill({
  source,
  target,
}: {
  source: React.ReactNode;
  target: React.ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-center gap-2 rounded-lg border border-primary/20 bg-accent/40 px-3 py-2 font-mono text-xs">
      <span className="rounded-md border border-border bg-card px-2 py-0.5 font-semibold text-foreground shadow-2xs">
        {source}
      </span>
      <ArrowRight className="size-3.5 shrink-0 text-brand-secondary" aria-hidden />
      <span className="rounded-md border border-primary/25 bg-card px-2 py-0.5 font-semibold text-primary shadow-2xs">
        {target}
      </span>
    </div>
  );
}
