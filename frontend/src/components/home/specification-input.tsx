"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import {
  FileTextIcon,
  SparklesIcon,
  ZapIcon,
  ArrowRightIcon,
  Loader2Icon,
} from "lucide-react";
import { toast } from "sonner";

import { Card } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Textarea } from "@/components/ui/textarea";
import { Button } from "@/components/ui/button";
import { FileDropzone } from "@/components/common/file-dropzone";
import { AttachedFileRow } from "@/components/common/attached-file-row";
import { useProjectStore } from "@/stores/project-store";

/** De-dupe key for an attached file. */
const fileKey = (f: File) => `${f.name}:${f.size}:${f.lastModified}`;

export function SpecificationInput() {
  const router = useRouter();
  const setPendingUpload = useProjectStore((s) => s.setPendingUpload);

  const [description, setDescription] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [isSubmitting, setIsSubmitting] = useState(false);

  // Require BOTH a written brief and at least one uploaded document.
  const canSubmit =
    !isSubmitting && description.trim().length > 0 && files.length > 0;

  function addFiles(incoming: File[]) {
    setFiles((prev) => {
      const seen = new Set(prev.map(fileKey));
      const merged = [...prev];
      for (const file of incoming) {
        if (!seen.has(fileKey(file))) {
          merged.push(file);
          seen.add(fileKey(file));
        }
      }
      return merged;
    });
  }

  function removeFile(target: File) {
    setFiles((prev) => prev.filter((f) => fileKey(f) !== fileKey(target)));
  }

  function handleSubmit() {
    if (!canSubmit) return;
    setIsSubmitting(true);
    setPendingUpload(files, description.trim());
    router.push("/project/new");
  }

  return (
    <Card className="flex flex-col gap-0 p-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <FileTextIcon className="size-4 text-brand-secondary" />
          <h2 className="font-heading text-base font-bold text-foreground">
            Specification Input
          </h2>
        </div>
        <Badge className="gap-1.5 bg-brand-secondary/15 text-brand-secondary">
          <span className="size-1.5 animate-pulse rounded-full bg-brand-secondary" />
          <span className="font-mono text-xs">Ready for Stream</span>
        </Badge>
      </div>

      {/* Prompt AI */}
      <div className="mt-3 flex justify-end">
        <button
          type="button"
          onClick={() => toast.info("Prompt AI assist is coming soon.")}
          className="flex items-center gap-1.5 text-sm font-medium text-primary transition-opacity hover:opacity-80"
        >
          <SparklesIcon className="size-4" />
          Prompt AI
        </button>
      </div>

      {/* Brief */}
      <Textarea
        value={description}
        onChange={(e) => setDescription(e.target.value)}
        placeholder="Describe your initial idea of your product..."
        className="mt-2 h-28 min-h-24 flex-none resize-y bg-muted/40 font-mono text-sm"
        disabled={isSubmitting}
      />

      {/* Attachments */}
      <p className="mt-5 flex-none font-mono text-xs uppercase tracking-widest text-muted-foreground">
        Attach source materials
      </p>

      <div className="mt-2 flex flex-1 flex-col gap-3">
        {files.length === 0 ? (
          <FileDropzone
            onFilesAccepted={addFiles}
            disabled={isSubmitting}
            className="flex-1"
          />
        ) : (
          <>
            <FileDropzone
              variant="compact"
              onFilesAccepted={addFiles}
              disabled={isSubmitting}
              trailing={
                <Badge className="shrink-0 bg-brand-secondary/15 font-mono text-xs text-brand-secondary">
                  {files.length} File{files.length > 1 ? "s" : ""} Attached
                </Badge>
              }
            />
            <div className="max-h-56 space-y-2 overflow-y-auto pr-1">
              {files.map((file) => (
                <AttachedFileRow
                  key={fileKey(file)}
                  file={file}
                  onRemove={() => removeFile(file)}
                />
              ))}
            </div>
          </>
        )}
      </div>

      {/* Submit */}
      <Button
        type="button"
        onClick={handleSubmit}
        disabled={!canSubmit}
        className="mt-5 h-11 w-full flex-none justify-between bg-gradient-brand font-mono text-sm text-white shadow-md shadow-brand-primary/20 transition-all hover:shadow-lg hover:brightness-105 disabled:bg-none disabled:bg-muted disabled:text-muted-foreground disabled:opacity-100 disabled:shadow-none"
      >
        <span className="flex items-center gap-2">
          {isSubmitting ? (
            <Loader2Icon className="size-4 animate-spin" />
          ) : (
            <ZapIcon className="size-4" />
          )}
          {isSubmitting ? "Starting…" : "Start Simulation"}
        </span>
        <ArrowRightIcon className="size-4" />
      </Button>
    </Card>
  );
}
