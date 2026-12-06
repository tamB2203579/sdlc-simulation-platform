"use client";

import { useRef, useState, type FormEvent } from "react";
import { createPortal } from "react-dom";
import { useRouter } from "next/navigation";
import { Loader2Icon, PlayIcon } from "lucide-react";
import { toast } from "sonner";

import { ApiError } from "@/api/client";
import { continueSimulation, createSimulation } from "@/api/simulation";
import { AttachedFileRow } from "@/components/common/attached-file-row";
import { BriefPolishButton } from "@/components/common/brief-polish-button";
import { PopupCloseButton } from "@/components/common/detail-popup";
import { FileDropzone } from "@/components/common/file-dropzone";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { useT } from "@/lib/i18n";

const fileKey = (f: File) => `${f.name}:${f.size}:${f.lastModified}`;

/** Start a simulation on a finished project: a new brief over its graph, or a continuation of an ended meeting. */
export function NewSimulationDialog({
  projectId,
  projectBrief,
  continueFrom,
  onClose,
}: {
  projectId: string;
  projectBrief?: string | null;
  /** Simulation to continue; omitted, the new simulation starts from the project graph alone. */
  continueFrom?: string;
  onClose: () => void;
}) {
  const { t, errorMessage: userErrorMessage } = useT();
  const router = useRouter();
  const [brief, setBrief] = useState(continueFrom ? "" : (projectBrief ?? ""));
  const [files, setFiles] = useState<File[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const [polishing, setPolishing] = useState(false);
  const briefRef = useRef<HTMLTextAreaElement>(null);

  const addFiles = (accepted: File[]) =>
    setFiles((prev) => [...prev, ...accepted.filter((f) => !prev.some((p) => fileKey(p) === fileKey(f)))]);

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    if (submitting || polishing) return;
    setSubmitting(true);
    try {
      const sim = continueFrom
        ? await continueSimulation(continueFrom, brief, files)
        : await createSimulation(projectId, null, brief.trim() === (projectBrief ?? "").trim() ? undefined : brief.trim());
      for (const skipped of sim.skipped_files ?? []) toast.warning(t("notifications.skippedFile", { name: skipped.filename }), { description: userErrorMessage(skipped.reason, t("notifications.serverError")) });
      router.push(`/simulation/${sim.simulation_id}`);
    } catch (error) {
      toast.error(
        error instanceof ApiError && error.status === 409 ? t("newSimulation.notEnded") : t("newSimulation.failed"),
      );
      setSubmitting(false);
    }
  }

  const close = submitting || polishing ? undefined : onClose;
  return createPortal(
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" onClick={close}>
      <form
        onSubmit={handleSubmit}
        className="flex max-h-[85vh] w-full max-w-lg flex-col overflow-hidden rounded-xl border border-primary/25 bg-card shadow-lg ring-1 ring-primary/10 duration-150 animate-in fade-in slide-in-from-bottom-1"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between gap-2.5 border-b border-primary/15 bg-accent/70 px-4 py-2.5">
          <span className="text-sm font-bold tracking-tight text-primary">
            {continueFrom ? t("newSimulation.continueTitle") : t("newSimulation.title")}
          </span>
          <PopupCloseButton onClick={close ?? (() => {})} label={t("newSimulation.cancel")} />
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto p-4">
          <p className="text-xs leading-relaxed text-muted-foreground">
            {continueFrom ? t("newSimulation.continueHint") : t("newSimulation.hint")}
          </p>
          <div className="space-y-1.5">
            <div className="flex items-center justify-between gap-2">
              <label htmlFor="simulation-brief" className="text-[11px] uppercase tracking-widest text-muted-foreground">
                {t("newSimulation.brief")}
              </label>
              <BriefPolishButton
                value={brief}
                onChange={setBrief}
                disabled={submitting}
                onFocusInput={() => briefRef.current?.focus()}
                onPolishingChange={setPolishing}
              />
            </div>
            <Textarea
              ref={briefRef}
              id="simulation-brief"
              value={brief}
              maxLength={4000}
              disabled={submitting || polishing}
              placeholder={continueFrom ? t("newSimulation.keepBrief") : undefined}
              onChange={(e) => setBrief(e.target.value)}
              className="min-h-28 text-sm"
            />
          </div>
          {continueFrom && (
            <div className="space-y-2">
              <span className="text-[11px] uppercase tracking-widest text-muted-foreground">
                {t("newSimulation.documents")}
              </span>
              <FileDropzone variant="compact" onFilesAccepted={addFiles} disabled={submitting} />
              {files.map((file) => (
                <AttachedFileRow
                  key={fileKey(file)}
                  file={file}
                  onRemove={() => setFiles((prev) => prev.filter((f) => fileKey(f) !== fileKey(file)))}
                />
              ))}
            </div>
          )}
        </div>

        <div className="flex items-center justify-end gap-2 border-t border-border px-4 py-3">
          <Button type="button" variant="outline" onClick={onClose} disabled={submitting || polishing}>
            {t("newSimulation.cancel")}
          </Button>
          <Button type="submit" disabled={submitting || polishing} className="bg-primary text-primary-foreground">
            {submitting ? <Loader2Icon className="animate-spin" /> : <PlayIcon />}
            {t("newSimulation.start")}
          </Button>
        </div>
      </form>
    </div>,
    document.body,
  );
}
