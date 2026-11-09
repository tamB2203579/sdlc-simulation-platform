"use client";

/**
 * Floating agent dock of the review step, anchored bottom-right so the
 * requirement being reviewed stays visible:
 *   Report Agent  the step-4 report chat (rewrite proposals apply to a draft)
 *   Ask Agents    question the simulated stakeholders from their meeting memory
 * Both modes stay mounted, and so does the dock once opened, so closing it or
 * switching modes never loses a conversation.
 */

import { Bot, Users, X } from "lucide-react";

import type { AgentProfile } from "@/api/simulation";
import { ReportChatPane } from "@/components/step4/report-chat-pane";
import { StakeholderChat, type AskFocus } from "@/components/step5/stakeholder-chat";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

export type DockMode = "report" | "ask";

const MODES: { id: DockMode; Icon: typeof Bot; key: string }[] = [
  { id: "report", Icon: Bot, key: "R" },
  { id: "ask", Icon: Users, key: "A" },
];

interface AgentDockProps {
  open: boolean;
  mode: DockMode;
  onModeChange: (mode: DockMode) => void;
  onClose: () => void;
  simulationId: string;
  projectId?: string;
  graphId?: string;
  askFocus: AskFocus | null;
  onClearAskFocus: () => void;
  onPin: ((persona: AgentProfile, text: string) => Promise<boolean>) | null;
}

export function AgentDock({
  open,
  mode,
  onModeChange,
  onClose,
  simulationId,
  projectId,
  graphId,
  askFocus,
  onClearAskFocus,
  onPin,
}: AgentDockProps) {
  const { t } = useT();

  return (
    <div
      role="dialog"
      aria-label={t("step5.dock.aria")}
      className={cn(
        "fixed inset-x-3 bottom-3 z-50 flex h-[min(78vh,760px)] flex-col overflow-hidden rounded-2xl border border-border bg-card shadow-2xl ring-1 ring-foreground/10 sm:inset-x-auto sm:right-5 sm:bottom-5 sm:w-[min(42vw,580px)] sm:min-w-[380px]",
        "animate-in fade-in slide-in-from-bottom-4 duration-200",
        !open && "hidden",
      )}
    >
      <header className="flex shrink-0 items-center gap-2 border-b border-border/70 px-3 py-2.5">
        <div role="tablist" aria-label={t("step5.dock.aria")} className="inline-flex rounded-lg bg-muted/60 p-0.5">
          {MODES.map(({ id, Icon, key }) => (
            <button
              key={id}
              type="button"
              role="tab"
              aria-selected={mode === id}
              onClick={() => onModeChange(id)}
              className={cn(
                "inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium transition-colors",
                mode === id ? "bg-background text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground",
              )}
            >
              <Icon className="size-3.5" aria-hidden />
              {t(`step5.dock.${id}`)}
              <kbd className="hidden rounded border border-border px-1 font-mono text-[9px] text-muted-foreground sm:inline">
                {key}
              </kbd>
            </button>
          ))}
        </div>
        {mode === "ask" ? (
          <p className="hidden min-w-0 flex-1 truncate text-[11px] text-muted-foreground md:block">
            {t("step5.dock.askHint")}
          </p>
        ) : null}
        <button
          type="button"
          onClick={onClose}
          aria-label={t("step5.dock.close")}
          title={`${t("step5.dock.close")} (Esc)`}
          className="ml-auto inline-flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground"
        >
          <X className="size-4" aria-hidden />
        </button>
      </header>

      <ReportChatPane
        simulationId={simulationId}
        projectId={projectId}
        graphId={graphId}
        suggestions={false}
        minApplyAllProposals={2}
        className={cn("flex flex-1 rounded-none ring-0", mode !== "report" && "hidden")}
      />
      <StakeholderChat
        simulationId={simulationId}
        projectId={projectId}
        graphId={graphId}
        focus={askFocus}
        onClearFocus={onClearAskFocus}
        onPin={onPin}
        className={cn("flex-1", mode !== "ask" && "hidden")}
      />
    </div>
  );
}
