"use client";

/**
 * Workspace top bar: brand mark, a center segmented control switching the
 * layout between Graph-only / Split / Workbench-only, and a language selector.
 */

import Image from "next/image";
import Link from "next/link";
import { Columns2, LayoutList, Share2 } from "lucide-react";
import { APP_NAME } from "@/lib/constants";
import { useT } from "@/lib/i18n";
import { LanguageToggle } from "@/components/common/language-toggle";
import { cn } from "@/lib/utils";

export type WorkspaceView = "graph" | "split" | "workbench";

const VIEWS: { id: WorkspaceView; Icon: typeof Share2 }[] = [
  { id: "graph", Icon: Share2 },
  { id: "split", Icon: Columns2 },
  { id: "workbench", Icon: LayoutList },
];

interface WorkspaceTopbarProps {
  view: WorkspaceView;
  onViewChange: (view: WorkspaceView) => void;
}

export function WorkspaceTopbar({ view, onViewChange }: WorkspaceTopbarProps) {
  const { t } = useT();
  return (
    <header className="sticky top-0 z-40 w-full border-b border-border/70 bg-card/85 backdrop-blur">
      <div className="flex h-16 w-full items-center justify-between gap-4 px-6">
        {/* Brand (left) */}
        <div className="flex flex-1 items-center justify-start">
          <Link href="/" className="flex shrink-0 items-center gap-2.5">
            <Image
              src="/agora-logo.png"
              alt={`${APP_NAME} logo`}
              width={32}
              height={32}
              className="h-8 w-8 rounded-md object-contain"
              priority
            />
            <span className="font-heading text-xl font-bold tracking-tight">
              {APP_NAME}
            </span>
          </Link>
        </div>

        {/* Segmented view switch (center) */}
        <div
          role="tablist"
          aria-label={t("workspaceTopbar.viewAria")}
          className="flex items-center gap-1 rounded-xl border border-border bg-muted/60 p-1"
        >
          {VIEWS.map(({ id, Icon }) => {
            const active = view === id;
            return (
              <button
                key={id}
                type="button"
                role="tab"
                aria-selected={active}
                onClick={() => onViewChange(id)}
                className={cn(
                  "inline-flex cursor-pointer items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm font-medium transition-all duration-200 active:scale-95",
                  active
                    ? "bg-card text-foreground shadow-sm ring-1 ring-foreground/10"
                    : "text-muted-foreground hover:bg-card/50 hover:text-foreground",
                )}
              >
                <Icon className="size-4" aria-hidden />
                {t(`workspaceTopbar.views.${id}`)}
              </button>
            );
          })}
        </div>

        {/* Language switch (far right) */}
        <div className="flex flex-1 items-center justify-end">
          <LanguageToggle />
        </div>
      </div>
    </header>
  );
}
