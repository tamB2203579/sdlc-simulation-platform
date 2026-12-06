"use client";

import Link from "next/link";
import { AlertCircle, ArrowLeft, Pencil, RotateCcw, X } from "lucide-react";
import { chatFailure } from "@/lib/chat-error";
import { useT } from "@/lib/i18n";

export function ChatErrorBanner({ error, onRetry, onDismiss, onEdit }: {
  error: Error;
  onRetry: () => void;
  onDismiss: () => void;
  onEdit: () => void;
}) {
  const { t } = useT();
  const failure = chatFailure(error);
  const actionClass = "inline-flex shrink-0 items-center gap-1 rounded-sm font-medium underline-offset-2 hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-current";
  return (
    <div role="alert" className="mx-4 mb-2 flex flex-wrap items-start gap-x-3 gap-y-2 rounded-lg border border-destructive/20 bg-destructive/5 px-3 py-2.5 text-xs text-destructive">
      <AlertCircle className="mt-0.5 size-3.5 shrink-0" aria-hidden />
      <p className="min-w-0 flex-1 basis-40 leading-relaxed">{t(failure.messageKey)}</p>
      {failure.action === "home" ? (
        <Link href="/" className={actionClass}><ArrowLeft className="size-3" aria-hidden />{t("userErrors.backToProjects")}</Link>
      ) : failure.action === "reload" ? (
        <button type="button" onClick={() => window.location.reload()} className={actionClass}><RotateCcw className="size-3" aria-hidden />{t("userErrors.reload")}</button>
      ) : failure.action === "edit" ? (
        <button type="button" onClick={onEdit} className={actionClass}><Pencil className="size-3" aria-hidden />{t("userErrors.editMessage")}</button>
      ) : (
        <button type="button" onClick={onRetry} className={actionClass}><RotateCcw className="size-3" aria-hidden />{t("agent.retry")}</button>
      )}
      <button type="button" onClick={onDismiss} aria-label={t("agent.dismiss")} className="inline-flex size-4 shrink-0 items-center justify-center rounded-sm focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-current"><X className="size-3.5" aria-hidden /></button>
    </div>
  );
}
