"use client";

/**
 * Dark console panel streaming build/system events for the active phase.
 * Mono log lines with severity dots; auto-scrolls to the newest line and
 * provides a trash control to clear the buffer.
 */

import { useEffect, useRef } from "react";
import { Trash2, Zap } from "lucide-react";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

export interface LogLine {
  id: string;
  time: string;
  level: "info" | "success" | "warn";
  message: string;
}

const LEVEL_DOT: Record<LogLine["level"], string> = {
  info: "bg-sky-400",
  success: "bg-emerald-400",
  warn: "bg-amber-400",
};

export interface LiveStatus {
  message: string;
  elapsedSeconds?: number;
}

interface SystemDashboardProps {
  logs: LogLine[];
  onClear: () => void;
  title?: string;
  className?: string;
  liveStatus?: LiveStatus;
}

export function SystemDashboard({
  logs,
  onClear,
  title,
  className,
  liveStatus,
}: SystemDashboardProps) {
  const { t } = useT();
  const logContainerRef = useRef<HTMLDivElement>(null);

  // Auto-scroll to the latest log entry whenever `logs` updates
  useEffect(() => {
    const el = logContainerRef.current;
    if (el) {
      el.scrollTop = el.scrollHeight;
    }
  }, [logs]);

  return (
    <section
      className={cn(
        "overflow-hidden rounded-xl border border-slate-800 bg-[#070d19] text-slate-200 shadow-inner",
        className,
      )}
    >
      <header className="flex items-center justify-between border-b border-white/10 px-4 py-2.5">
        <div className="flex items-center gap-2">
          <Zap className="size-4 text-sky-400" aria-hidden />
          <span className="font-mono text-xs font-semibold tracking-widest text-slate-300">
            {title ?? t("systemDashboard.title")}
          </span>
        </div>
        <button
          type="button"
          onClick={onClear}
          aria-label={t("systemDashboard.clearAria")}
          className="inline-flex size-7 items-center justify-center rounded-md text-slate-400 transition-colors hover:bg-white/10 hover:text-slate-200"
        >
          <Trash2 className="size-3.5" aria-hidden />
        </button>
      </header>

      <div
        ref={logContainerRef}
        className="h-40 space-y-1.5 overflow-y-auto px-4 py-3 font-mono text-xs leading-relaxed"
        role="log"
        aria-live="polite"
      >
        {logs.length === 0 ? (
          <p className="text-slate-500">{t("systemDashboard.noEvents")}</p>
        ) : (
          logs.map((line) => (
            <div key={line.id} className="flex items-start gap-2.5">
              <span className="shrink-0 tabular-nums text-slate-500">
                {line.time}
              </span>
              <span
                className={cn(
                  "mt-1.5 size-1.5 shrink-0 rounded-full",
                  LEVEL_DOT[line.level],
                )}
                aria-hidden
              />
              <span className="text-slate-300">{line.message}</span>
            </div>
          ))
        )}
      </div>

      {liveStatus && (
        <div className="flex items-center justify-between border-t border-white/10 bg-slate-900/90 px-4 py-2 font-mono text-xs">
          <div className="flex min-w-0 items-center gap-2">
            <span className="relative flex size-2 shrink-0">
              <span className="absolute inline-flex size-full animate-ping rounded-full bg-amber-400 opacity-75" />
              <span className="relative inline-flex size-2 rounded-full bg-amber-400" />
            </span>
            <span className="truncate font-medium text-amber-300">
              {liveStatus.message}
            </span>
          </div>
          {typeof liveStatus.elapsedSeconds === "number" && (
            <span className="ml-3 shrink-0 font-mono text-[11px] tabular-nums text-slate-400">
              {Math.floor(liveStatus.elapsedSeconds / 60)
                .toString()
                .padStart(2, "0")}
              :
              {(liveStatus.elapsedSeconds % 60)
                .toString()
                .padStart(2, "0")}
            </span>
          )}
        </div>
      )}
    </section>
  );
}
