"use client";

/**
 * Inline box for telling the report agent what to change before it rewrites a
 * requirement or a chapter. Leaving it empty keeps the default refine (or the
 * error fix, when there are errors).
 */

import { useState } from "react";
import { Sparkles, TriangleAlert } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { useT } from "@/lib/i18n";

interface RefineRequestBoxProps {
  /** Shown above the box: the errors the agent will also be asked to fix. */
  errorCount?: number;
  onSubmit: (request: string) => void;
  onCancel: () => void;
}

export function RefineRequestBox({ errorCount = 0, onSubmit, onCancel }: RefineRequestBoxProps) {
  const { t } = useT();
  const [text, setText] = useState("");

  const submit = () => onSubmit(text.trim().slice(0, 1500));

  return (
    <div className="space-y-2 rounded-lg border border-primary/25 bg-primary/5 p-2.5">
      {errorCount > 0 ? (
        <p className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
          <TriangleAlert className="size-3 shrink-0 text-destructive" aria-hidden />
          {t("step5.refine.errorsIncluded", { count: errorCount })}
        </p>
      ) : null}
      <Textarea
        value={text}
        onChange={(event) => setText(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
            event.preventDefault();
            submit();
          } else if (event.key === "Escape") {
            onCancel();
          }
        }}
        placeholder={t("step5.refine.placeholder")}
        aria-label={t("step5.refine.placeholder")}
        className="min-h-16 bg-background text-sm"
        autoFocus
      />
      <div className="flex items-center justify-end">
        <div className="flex gap-1.5">
          <Button size="sm" variant="ghost" onClick={onCancel}>
            {t("step5.cancel")}
          </Button>
          <Button size="sm" onClick={submit}>
            <Sparkles aria-hidden />
            {t(text.trim() ? "step5.refine.send" : "step5.refine.auto")}
          </Button>
        </div>
      </div>
    </div>
  );
}
