"use client";

/** Workspace top bar: brand, Graph / Split / Workbench switch and language selector. */

import Image from "next/image";
import Link from "next/link";
import type { ReactNode } from "react";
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
  actions?: ReactNode;
}

export function WorkspaceTopbar({ view, onViewChange, actions }: WorkspaceTopbarProps) {
  const { t } = useT();
  return (
    <header className={cn(
      "sticky top-0 z-40 w-full border-b border-border/70 bg-card/85 backdrop-blur",
      actions && "max-md:pb-11",
    )}>
      <div className={cn(
        "flex h-16 w-full items-center justify-between gap-4 px-6",
        actions && "max-sm:gap-2 max-sm:px-3",
      )}>
        <div className="flex flex-1 items-center justify-start">
          <Link href="/" className="flex shrink-0 items-center gap-2.5">
            <Image
              src="/agora-logo.png"
              alt={t("header.logoAlt", { app: APP_NAME })}
              width={32}
              height={32}
              className="h-8 w-8 rounded-md object-contain"
              priority
            />
            <span className={cn("font-heading text-xl font-bold tracking-tight", actions && "max-sm:hidden")}>
              {APP_NAME}
            </span>
          </Link>
        </div>

        <div
          role="tablist"
          aria-label={t("workspaceTopbar.viewAria")}
          className="flex items-center gap-1 rounded-xl border border-border bg-muted/60 p-1"
        >
          {VIEWS.map(({ id, Icon }) => {
            const active = view === id;
            const label = t(`workspaceTopbar.views.${id}`);
            return (
              <button
                key={id}
                type="button"
                role="tab"
                aria-label={label}
                aria-selected={active}
                onClick={() => onViewChange(id)}
                title={label}
                className={cn(
                  "inline-flex size-9 cursor-pointer items-center justify-center rounded-lg transition-all duration-200 active:scale-95",
                  active
                    ? "bg-card text-foreground shadow-sm ring-1 ring-foreground/10"
                    : "text-muted-foreground hover:bg-card/50 hover:text-foreground",
                )}
              >
                <Icon className="size-4" aria-hidden />
              </button>
            );
          })}
        </div>

        <div className="flex flex-1 items-center justify-end gap-2">
          {actions && (
            <div className="flex shrink-0 items-center justify-end gap-2 max-md:absolute max-md:inset-x-0 max-md:top-16 max-md:h-11 max-md:border-t max-md:border-border/70 max-md:px-3">
              {actions}
            </div>
          )}
          <LanguageToggle />
        </div>
      </div>
    </header>
  );
}
