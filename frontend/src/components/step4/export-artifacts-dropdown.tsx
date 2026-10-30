"use client";

/**
 * Export menu (S3-07) for the Step 4 report topbar. Each item downloads one format from the backend
 * export endpoint (S3-05); the browser handles the download via the Content-Disposition header.
 */

import { useEffect, useRef, useState } from "react";
import { Download, ChevronDown, type LucideIcon } from "lucide-react";
import { FileText, FileType, FileCode, Workflow, Package } from "lucide-react";

import { exportUrl, type ExportFormat } from "@/api/report";
import type { ExportArtifactsDropdownProps } from "@/components/step4/types";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

const FORMATS: { fmt: ExportFormat; Icon: LucideIcon }[] = [
  { fmt: "md", Icon: FileText },
  { fmt: "pdf", Icon: FileType },
  { fmt: "docx", Icon: FileCode },
  { fmt: "drawio", Icon: Workflow },
  { fmt: "zip", Icon: Package },
];

export function ExportArtifactsDropdown({ reportId }: ExportArtifactsDropdownProps) {
  const { t } = useT();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const disabled = !reportId;

  useEffect(() => {
    if (!open) return;
    function onDown(e: MouseEvent) {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    }
    window.addEventListener("mousedown", onDown);
    return () => window.removeEventListener("mousedown", onDown);
  }, [open]);

  const download = (fmt: ExportFormat) => {
    if (!reportId) return;
    const a = document.createElement("a");
    a.href = exportUrl(reportId, fmt);
    a.rel = "noopener";
    document.body.appendChild(a);
    a.click();
    a.remove();
    setOpen(false);
  };

  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        disabled={disabled}
        onClick={() => setOpen((v) => !v)}
        aria-haspopup="menu"
        aria-expanded={open}
        className="inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-lg border border-border bg-background px-2.5 text-xs font-medium text-foreground transition-colors hover:bg-muted disabled:cursor-not-allowed disabled:opacity-50"
        title={t("step4.report.export")}
      >
        <Download className="size-3.5" aria-hidden />
        {t("step4.report.export")}
        <ChevronDown className="size-3" aria-hidden />
      </button>

      {open && !disabled && (
        <div
          role="menu"
          className="absolute right-0 top-full z-20 mt-1 w-40 overflow-hidden rounded-lg border border-border bg-card p-1 shadow-lg ring-1 ring-foreground/10"
        >
          {FORMATS.map(({ fmt, Icon }) => (
            <button
              key={fmt}
              type="button"
              role="menuitem"
              onClick={() => download(fmt)}
              className={cn(
                "flex w-full cursor-pointer items-center gap-2 rounded-md px-2.5 py-1.5 text-left text-xs font-medium text-foreground transition-colors hover:bg-muted",
              )}
            >
              <Icon className="size-3.5 text-muted-foreground" aria-hidden />
              {t(`step4.export.${fmt}`)}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
