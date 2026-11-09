"use client";

import { FileTextIcon, XIcon } from "lucide-react";
import { formatFileSize } from "@/lib/file-validation";
import { useT } from "@/lib/i18n";

interface AttachedFileRowProps {
  file: File;
  onRemove: () => void;
}

/** One attached-file row: icon (red for every type, on purpose), name, size and a remove control. */
export function AttachedFileRow({ file, onRemove }: AttachedFileRowProps) {
  const { t } = useT();
  return (
    <div className="flex items-center gap-3 rounded-lg border border-border bg-card px-3 py-2.5">
      <span className="flex size-8 shrink-0 items-center justify-center rounded-md bg-doc-accent/10">
        <FileTextIcon className="size-4 text-doc-accent" />
      </span>
      <div className="min-w-0 flex-1">
        <p className="truncate font-mono text-sm text-foreground">
          {file.name}
        </p>
        <p className="text-xs text-muted-foreground">
          {formatFileSize(file.size)}
        </p>
      </div>
      <button
        type="button"
        onClick={onRemove}
        aria-label={t("attachedFile.removeAria", { name: file.name })}
        className="shrink-0 rounded-md p-1 text-muted-foreground transition-colors hover:bg-accent hover:text-foreground"
      >
        <XIcon className="size-4" />
      </button>
    </div>
  );
}
