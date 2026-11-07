"use client";

/**
 * SRS outline: one row per chapter, one indent per subsection.
 *
 * The tree is data-driven — NASA produces six chapters, IEEE and Agile five —
 * and grows as the compiler publishes sections, so it doubles as the progress
 * indicator: the last row carries a spinner while its chapter is being written.
 * Clicking a row scrolls the editor (or preview) to that anchor.
 */

import { Loader2 } from "lucide-react";

import type { SrsOutlineTreeProps } from "@/components/step4/types";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

export function SrsOutlineTree({
  sections,
  activeAnchor,
  generating = false,
  onSelect,
  renderBadge,
  className,
}: SrsOutlineTreeProps) {
  const { t } = useT();

  return (
    <nav
      aria-label={t("step4.report.outline.title")}
      className={cn("min-h-0 overflow-y-auto px-2 py-3", className)}
    >
      <p className="px-2 pb-2 font-mono text-[10px] font-semibold uppercase tracking-widest text-muted-foreground">
        {t("step4.report.outline.title")}
      </p>

      {sections.length === 0 ? (
        <p className="px-2 py-1 text-xs leading-relaxed text-muted-foreground">
          {t("step4.report.outline.empty")}
        </p>
      ) : (
        <ol className="space-y-0.5">
          {sections.map((section, index) => {
            const isWriting = generating && index === sections.length - 1;
            const hasBody = !isWriting;
            return (
              <li key={section.anchor}>
                <button
                  type="button"
                  disabled={!hasBody}
                  onClick={() => onSelect(section.anchor)}
                  aria-current={activeAnchor === section.anchor ? "location" : undefined}
                  className={cn(
                    "flex w-full items-start gap-1.5 rounded-md px-2 py-1.5 text-left text-xs leading-snug transition-colors",
                    activeAnchor === section.anchor
                      ? "bg-primary/10 font-medium text-primary"
                      : "text-foreground/80 hover:bg-muted/60",
                    !hasBody && "cursor-default text-muted-foreground",
                  )}
                >
                  <span className="min-w-0 flex-1 truncate">{section.title}</span>
                  {isWriting ? (
                    <Loader2 className="mt-0.5 size-3 shrink-0 animate-spin text-primary" aria-hidden />
                  ) : (
                    renderBadge?.(section)
                  )}
                </button>

                {section.children?.length ? (
                  <ol className="mt-0.5 space-y-0.5 border-l border-border/60 pl-3 ml-3">
                    {section.children.map((child) => (
                      <li key={child.anchor}>
                        <button
                          type="button"
                          onClick={() => onSelect(child.anchor)}
                          aria-current={activeAnchor === child.anchor ? "location" : undefined}
                          className={cn(
                            "block w-full truncate rounded-md px-2 py-1 text-left text-[11px] leading-snug text-muted-foreground transition-colors hover:bg-muted/60 hover:text-foreground",
                            activeAnchor === child.anchor && "bg-primary/10 text-primary",
                          )}
                        >
                          {child.title}
                        </button>
                      </li>
                    ))}
                  </ol>
                ) : null}
              </li>
            );
          })}
        </ol>
      )}
    </nav>
  );
}
