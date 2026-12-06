"use client";

import { useState } from "react";
import { Loader2Icon, SparklesIcon, Undo2Icon } from "lucide-react";
import { toast } from "sonner";

import { useT } from "@/lib/i18n";
import { localizedFetch } from "@/api/client";

/** Action button (plus an Undo toggle) that refines a rough brief via Next.js `/api/polish-brief`. */
export function BriefPolishButton({
  value,
  onChange,
  disabled,
  onFocusInput,
  onPolishingChange,
}: {
  value: string;
  onChange: (next: string) => void;
  disabled?: boolean;
  onFocusInput?: () => void;
  onPolishingChange?: (polishing: boolean) => void;
}) {
  const { t, lang } = useT();
  const [polishing, setPolishing] = useState(false);
  const [previousBrief, setPreviousBrief] = useState<string | null>(null);

  async function handlePolish() {
    if (disabled || polishing) return;
    const draft = value.trim();
    if (!draft) {
      toast.info(t("specInput.promptAiEmpty"));
      onFocusInput?.();
      return;
    }
    setPolishing(true);
    onPolishingChange?.(true);
    try {
      const response = await localizedFetch("/api/polish-brief", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          brief: value,
          language: lang,
        }),
      });
      const payload = (await response.json().catch(() => null)) as { polishedBrief?: string } | null;
      if (!response.ok || !payload?.polishedBrief) {
        throw new Error("specInput.promptAiFailed");
      }
      setPreviousBrief(value);
      onChange(payload.polishedBrief);
      toast.success(t("specInput.promptAiDone"));
    } catch {
      toast.error(t("specInput.promptAiFailed"));
    } finally {
      setPolishing(false);
      onPolishingChange?.(false);
    }
  }

  function handleUndo() {
    if (previousBrief === null || disabled || polishing) return;
    onChange(previousBrief);
    setPreviousBrief(null);
  }

  return (
    <div className="flex items-center gap-3">
      {previousBrief !== null && (
        <button
          type="button"
          onClick={handleUndo}
          disabled={disabled || polishing}
          className="flex items-center gap-1 text-xs font-medium text-muted-foreground transition-colors hover:text-foreground disabled:pointer-events-none disabled:opacity-50"
        >
          <Undo2Icon className="size-3.5" />
          {t("specInput.promptAiUndo")}
        </button>
      )}
      <button
        type="button"
        onClick={handlePolish}
        disabled={disabled || polishing}
        className="flex items-center gap-1.5 text-sm font-medium text-primary transition-opacity hover:opacity-80 disabled:pointer-events-none disabled:opacity-50"
      >
        {polishing ? (
          <Loader2Icon className="size-4 animate-spin" />
        ) : (
          <SparklesIcon className="size-4" />
        )}
        {polishing ? t("specInput.promptAiLoading") : t("specInput.promptAi")}
      </button>
    </div>
  );
}
