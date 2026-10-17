"use client";

import { useId, useRef, useState, type DragEvent } from "react";
import { UploadCloudIcon } from "lucide-react";
import { toast } from "sonner";
import { cn } from "@/lib/utils";
import { useT } from "@/lib/i18n";
import { validateFile } from "@/lib/file-validation";
import { ALLOWED_EXTENSIONS, FILE_ACCEPT_ATTR } from "@/lib/constants";

const SUPPORTED_LABEL = ALLOWED_EXTENSIONS.map((e) => `.${e}`).join(", ");

interface FileDropzoneProps {
  /** Called with the files that pass validation. */
  onFilesAccepted: (files: File[]) => void;
  /**
   * "empty" = large centered prompt (no files yet);
   * "compact" = slim bar shown above an existing file list.
   */
  variant?: "empty" | "compact";
  /** Trailing adornment for the compact variant (e.g. a count badge). */
  trailing?: React.ReactNode;
  disabled?: boolean;
  /** Extra classes for the root element (e.g. to let it grow). */
  className?: string;
}

/**
 * Drag-and-drop + click-to-browse file input. Validates each file against the
 * shared whitelist/size cap and surfaces rejects as toasts; only valid files
 * reach `onFilesAccepted`. Reused for both the empty and attached states.
 */
export function FileDropzone({
  onFilesAccepted,
  variant = "empty",
  trailing,
  disabled = false,
  className,
}: FileDropzoneProps) {
  const { t } = useT();
  const inputId = useId();
  const inputRef = useRef<HTMLInputElement>(null);
  const [isDragging, setIsDragging] = useState(false);

  function handleFiles(fileList: FileList | null) {
    if (!fileList || fileList.length === 0) return;
    const accepted: File[] = [];
    for (const file of Array.from(fileList)) {
      const result = validateFile(file);
      if (result.ok) {
        accepted.push(file);
      } else {
        toast.error(result.error);
      }
    }
    if (accepted.length > 0) onFilesAccepted(accepted);
  }

  function handleDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setIsDragging(false);
    if (disabled) return;
    handleFiles(event.dataTransfer.files);
  }

  function handleDragOver(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    if (!disabled) setIsDragging(true);
  }

  function openPicker() {
    if (!disabled) inputRef.current?.click();
  }

  const hiddenInput = (
    <input
      id={inputId}
      ref={inputRef}
      type="file"
      multiple
      accept={FILE_ACCEPT_ATTR}
      className="sr-only"
      disabled={disabled}
      onChange={(e) => {
        handleFiles(e.target.files);
        e.target.value = ""; // allow re-selecting the same file
      }}
    />
  );

  if (variant === "compact") {
    return (
      <div
        onDrop={handleDrop}
        onDragOver={handleDragOver}
        onDragLeave={() => setIsDragging(false)}
        className={cn(
          "flex items-center gap-3 rounded-lg border border-dashed px-4 py-3 transition-all duration-200",
          isDragging
            ? "scale-[1.01] border-solid border-primary bg-accent/60 shadow-md shadow-brand-primary/15"
            : "border-border",
          disabled && "opacity-60",
          className,
        )}
      >
        {hiddenInput}
        <UploadCloudIcon className="size-5 shrink-0 text-primary" />
        <p className="flex-1 font-mono text-xs text-muted-foreground">
          {t("dropzone.drop")}
          <button
            type="button"
            onClick={openPicker}
            className="font-medium text-primary hover:underline"
          >
            {t("dropzone.browse")}
          </button>
        </p>
        {trailing}
      </div>
    );
  }

  return (
    <div
      role="button"
      tabIndex={0}
      onClick={openPicker}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          openPicker();
        }
      }}
      onDrop={handleDrop}
      onDragOver={handleDragOver}
      onDragLeave={() => setIsDragging(false)}
      className={cn(
        "flex min-h-40 cursor-pointer flex-col items-center justify-center gap-3 rounded-xl border border-dashed px-6 py-10 text-center transition-all duration-200",
        isDragging
          ? "scale-[1.02] border-solid border-primary bg-accent/60 shadow-lg shadow-brand-primary/20 ring-2 ring-primary/30"
          : "border-border hover:border-primary/50 hover:bg-accent/30 hover:shadow-sm",
        disabled && "cursor-not-allowed opacity-60",
        className,
      )}
    >
      {hiddenInput}
      <span
        className={cn(
          "flex size-11 items-center justify-center rounded-full transition-colors",
          isDragging ? "bg-primary text-white" : "bg-accent text-primary",
        )}
      >
        <UploadCloudIcon className="size-5" />
      </span>
      <p className="font-mono text-sm text-foreground">
        {isDragging ? (
          t("dropzone.release")
        ) : (
          <>
            {t("dropzone.drop")}
            <span className="font-medium text-primary hover:underline">
              {t("dropzone.browse")}
            </span>
          </>
        )}
      </p>
      <p className="font-mono text-xs text-muted-foreground">
        {t("dropzone.supports", { formats: SUPPORTED_LABEL })}
      </p>
    </div>
  );
}
