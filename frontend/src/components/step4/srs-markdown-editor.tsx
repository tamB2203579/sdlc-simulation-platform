"use client";

/** SRS editor/preview: read-only while generating, editable when completed (Save or Ctrl/Cmd+S makes a version). */

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import dynamic from "next/dynamic";
import {
  ArrowDown,
  Check,
  Eye,
  History,
  Loader2,
  Pencil,
  RefreshCw,
  Save,
  TriangleAlert,
} from "lucide-react";
import { toast } from "sonner";

import type { ReportSection } from "@/api/report";
import { SelectionFloatingToolbar } from "@/components/step4/selection-floating-toolbar";
import { SrsMarkdown, SrsStreamingMarkdown } from "@/components/step4/srs-markdown";
import { SrsWritingIndicator } from "@/components/step4/srs-writing-indicator";
import { useSrsSync } from "@/components/step4/srs-sync-context";
import type {
  EditorJumpTarget,
  EditorViewMode,
  PendingScroll,
  SaveState,
  SelectionIntent,
  SrsMarkdownEditorProps,
} from "@/components/step4/types";
import { useT } from "@/lib/i18n";
import { locatePassage } from "@/lib/report/locate-passage";
import { REQ_ID_PATTERN } from "@/lib/report/review";
import { splitBySections } from "@/lib/report/split-markdown";
import { cn } from "@/lib/utils";

const CodeMirrorEditor = dynamic(
  () => import("@/components/step4/codemirror-editor"),
  {
    ssr: false,
    loading: () => (
      <div className="flex h-full items-center justify-center">
        <Loader2 className="size-4 animate-spin text-muted-foreground" aria-hidden />
      </div>
    ),
  },
);

/** Delay before typing is shared with the other panes (local only, no request). */
const SYNC_MS = 300;
const STICKY_THRESHOLD_PX = 48;
/** Matches the agent's selection limit (`agentSelectionSchema.text`). */
const SELECTION_SOURCE_MAX = 8000;

/** Heading text for an outline anchor, or null when the document drifted. */
function titleForAnchor(sections: ReportSection[], anchor: string): string | null {
  for (const section of sections) {
    if (section.anchor === anchor) return section.title;
    for (const child of section.children ?? []) {
      if (child.anchor === anchor) return child.title;
    }
  }
  return null;
}

export function SrsMarkdownEditor({
  sections,
  streamText,
  streaming,
  waiting,
  onSkipReveal,
}: SrsMarkdownEditorProps) {
  const { t, errorMessage: userErrorMessage } = useT();
  const {
    report,
    clauseRequest,
    clearClauseRequest,
    sectionRequest,
    clearSectionRequest,
    activeRequirementId,
    setActiveRequirementId,
    focusGraph,
    injectAgent,
    resolveNodeIds,
  } = useSrsSync();

  const { phase, markdown, document: doc } = report;
  // While the compiler writes, the preview follows the text and nothing is editable.
  const isLive = streaming;
  const editable = phase === "completed" && !streaming;

  const [viewMode, setViewMode] = useState<EditorViewMode>("preview");
  const [draft, setDraft] = useState(markdown);
  const [saveStatus, setSaveStatus] = useState<Exclude<SaveState, "dirty">>("idle");
  const [stuck, setStuck] = useState(true);
  const [jumpTo, setJumpTo] = useState<EditorJumpTarget | null>(null);

  const contentRef = useRef<HTMLDivElement | null>(null);
  const previewRef = useRef<HTMLDivElement | null>(null);
  const draftRef = useRef(draft);
  const markdownRef = useRef(markdown);
  const sharedDraftRef = useRef<string | null>(null);
  const pendingScrollRef = useRef<PendingScroll | null>(null);
  const stuckRef = useRef(true);

  useLayoutEffect(() => {
    draftRef.current = draft;
    markdownRef.current = markdown;
  });

  const target = isLive ? streamText : draft;
  const dirty = editable && draft !== report.savedMarkdown;
  const saving = saveStatus === "saving";
  const saveState: SaveState =
    saveStatus === "idle" || saveStatus === "saved" ? (dirty ? "dirty" : saveStatus) : saveStatus;

  // Adopt outside changes (applied rewrite, opened version, reload), not the echo of our own typing.
  useEffect(() => {
    if (sharedDraftRef.current === markdown) {
      sharedDraftRef.current = null;
      return;
    }
    if (draftRef.current !== markdown) setDraft(markdown);
  }, [markdown]);

  // Reading is the sensible default while the compiler owns the document.
  const [seenLive, setSeenLive] = useState(false);
  if (isLive !== seenLive) {
    setSeenLive(isLive);
    if (isLive) setViewMode("preview");
  }

  // Share typing with the other panes (agent, chat context); nothing is saved.
  useEffect(() => {
    if (!editable || draft === markdownRef.current) return;
    const timer = setTimeout(() => {
      sharedDraftRef.current = draft;
      report.edit(draft);
    }, SYNC_MS);
    return () => clearTimeout(timer);
  }, [draft, editable, report]);

  const persist = useCallback(async () => {
    if (!editable || saving) return;
    setSaveStatus("saving");
    const outcome = await report.save(draftRef.current);
    setSaveStatus(outcome === "readonly" ? "error" : outcome);
  }, [editable, report, saving]);

  const keepMine = useCallback(async () => {
    setSaveStatus("saving");
    const outcome = await report.keepMine(draftRef.current);
    setSaveStatus(outcome === "readonly" ? "error" : outcome);
  }, [report]);

  // Say why a save failed instead of only flagging it.
  useEffect(() => {
    if (report.saveFailure) {
      toast.error(t("step4.report.editor.saveError"), { description: userErrorMessage(report.saveFailure.message, t("notifications.serverError")) });
    }
  }, [report.saveFailure, t, userErrorMessage]);

  // Taking the newer version ends the conflict without a save of ours.
  const [seenConflict, setSeenConflict] = useState(report.conflict);
  if (report.conflict !== seenConflict) {
    setSeenConflict(report.conflict);
    if (!report.conflict) setSaveStatus((current) => (current === "conflict" ? "idle" : current));
  }

  // Ctrl/Cmd+S is the keyboard form of the Save button.
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (!(event.metaKey || event.ctrlKey)) return;
      if (event.key.toLowerCase() !== "s") return;
      event.preventDefault();
      if (dirty) void persist();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [dirty, persist]);

  // Unsaved edits live only in this tab, so warn before leaving the page.
  useEffect(() => {
    if (!dirty) return;
    const onBeforeUnload = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => window.removeEventListener("beforeunload", onBeforeUnload);
  }, [dirty]);

  const scrollToAnchor = useCallback((anchor: string) => {
    const node = previewRef.current;
    if (!node) return;
    const targetEl = node.querySelector(`#${CSS.escape(anchor)}`);
    targetEl?.scrollIntoView({ block: "start", behavior: "smooth" });
  }, []);

  // Outline click: scroll the preview, or hand the heading to CodeMirror while editing.
  useEffect(() => {
    if (!sectionRequest) return;
    const title = titleForAnchor(sections, sectionRequest.anchor);
    if (viewMode === "preview") {
      const frame = requestAnimationFrame(() => scrollToAnchor(sectionRequest.anchor));
      clearSectionRequest();
      return () => cancelAnimationFrame(frame);
    }
    if (title) {
      // eslint-disable-next-line react-hooks/set-state-in-effect -- hands a one-shot outline click to CodeMirror.
      setJumpTo({ title, nonce: sectionRequest.nonce });
    }
    clearSectionRequest();
  }, [clearSectionRequest, scrollToAnchor, sectionRequest, sections, viewMode]);

  // Resolve a graph → editor jump after the preview has rendered.
  useEffect(() => {
    if (viewMode !== "preview") return;
    const pending = pendingScrollRef.current;
    if (!pending) return;
    pendingScrollRef.current = null;
    const frame = requestAnimationFrame(() => {
      if (pending.type === "anchor") {
        scrollToAnchor(pending.value);
        return;
      }
      const node = previewRef.current?.querySelector(
        `[data-req-id="${CSS.escape(pending.value)}"]`,
      );
      node?.scrollIntoView({ block: "center", behavior: "smooth" });
    });
    return () => cancelAnimationFrame(frame);
  }, [scrollToAnchor, viewMode, target]);

  useEffect(() => {
    if (!clauseRequest) return;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- a jump from the graph must show the preview before it scrolls.
    setViewMode("preview");
    pendingScrollRef.current = { type: "req", value: clauseRequest.reqId };
    // Re-run the scroll effect even when the view mode was already "preview".
    const node = previewRef.current?.querySelector(
      `[data-req-id="${CSS.escape(clauseRequest.reqId)}"]`,
    );
    node?.scrollIntoView({ block: "center", behavior: "smooth" });
    clearClauseRequest();
  }, [clearClauseRequest, clauseRequest]);

  const handleReqClick = useCallback(
    (reqId: string) => {
      // Clicking the active badge again lifts the focus instead of leaving it stuck.
      if (activeRequirementId === reqId) {
        setActiveRequirementId(null);
        focusGraph([]);
        return;
      }
      const nodeIds = resolveNodeIds(reqId);
      if (nodeIds.length === 0) {
        toast.info(t("step4.report.sync.noGraphNodes"));
        return;
      }
      setActiveRequirementId(reqId);
      focusGraph(nodeIds);
    },
    [activeRequirementId, focusGraph, resolveNodeIds, setActiveRequirementId, t],
  );

  const handleSelectionAction = useCallback(
    (intent: SelectionIntent, text: string, instruction?: string) => {
      // Send the markdown source of the selection so a rewrite can replace it verbatim.
      const range = locatePassage(markdownRef.current, text);
      const source = range ? markdownRef.current.slice(range.start, range.end) : text;
      const passage = source.length <= SELECTION_SOURCE_MAX ? source : text;

      const reqIds = Array.from(passage.matchAll(new RegExp(REQ_ID_PATTERN.source, "g")), (match) => match[1]);
      const quoted = passage
        .trim()
        .split("\n")
        .map((line) => `> ${line}`)
        .join("\n");
      const userInstruction = instruction?.trim()
        ? instruction.trim()
        : t(`step4.report.selection.prompt.${intent}`);
      const prompt = `${quoted}\n\n${userInstruction}`;
      injectAgent({
        id: crypto.randomUUID(),
        prompt,
        selection: {
          text: passage,
          reqIds: Array.from(new Set(reqIds)),
          intent,
          instruction: instruction?.trim() || undefined,
        },
      });
    },
    [injectAgent, t],
  );

  // Keep the newest text in view while compiling, unless the user scrolled up.
  const onPreviewScroll = useCallback(() => {
    const node = previewRef.current;
    if (!node) return;
    const atBottom =
      node.scrollHeight - node.scrollTop - node.clientHeight < STICKY_THRESHOLD_PX;
    stuckRef.current = atBottom;
    setStuck(atBottom);
  }, []);

  useEffect(() => {
    if (!isLive || !stuckRef.current) return;
    const node = previewRef.current;
    if (node) node.scrollTop = node.scrollHeight;
  }, [isLive, target, waiting]);

  const chunks = useMemo(() => splitBySections(target, sections), [target, sections]);

  const saveLabel =
    saveState === "saving"
      ? t("step4.report.editor.saving")
      : saveState === "saved"
        ? t("step4.report.editor.saved")
        : saveState === "dirty"
          ? t("step4.report.editor.dirty")
          : saveState === "error"
            ? t("step4.report.editor.saveError")
            : saveState === "conflict"
              ? t("step4.report.editor.conflictShort")
              : isLive
                ? t("step4.report.stream.writing")
                : "";

  const drift = report.document?.traceability_drift;

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex shrink-0 items-center justify-between gap-2 border-b border-border/70 px-3 py-1.5">
        <div
          role="tablist"
          aria-label={t("step4.report.editor.viewAria")}
          className="flex items-center gap-0.5 rounded-lg border border-border bg-muted/60 p-0.5"
        >
          {(
            [
              { id: "preview", Icon: Eye, key: "preview" },
              { id: "edit", Icon: Pencil, key: "edit" },
            ] as const
          ).map(({ id, Icon, key }) => (
            <button
              key={id}
              type="button"
              role="tab"
              aria-selected={viewMode === id}
              onClick={() => setViewMode(id)}
              title={t(`step4.report.editor.${key}`)}
              className={cn(
                "inline-flex items-center gap-1.5 rounded-md px-2 py-1 text-[11px] font-medium transition-colors",
                viewMode === id
                  ? "bg-card text-foreground shadow-sm ring-1 ring-foreground/10"
                  : "text-muted-foreground hover:text-foreground",
              )}
            >
              <Icon className="size-3" aria-hidden />
              <span className="hidden sm:inline">{t(`step4.report.editor.${key}`)}</span>
            </button>
          ))}
        </div>

        <div className="flex min-w-0 items-center gap-2">
          {saveLabel ? (
            <span
              title={saveState === "error" ? userErrorMessage(report.saveFailure?.message ?? "", t("notifications.serverError")) : undefined}
              className="inline-flex min-w-0 items-center gap-1 truncate font-mono text-[10px] uppercase tracking-wide text-muted-foreground"
            >
              {saveState === "saving" ? (
                <Loader2 className="size-3 animate-spin" aria-hidden />
              ) : saveState === "saved" ? (
                <Check className="size-3 text-emerald-600" aria-hidden />
              ) : saveState === "error" || saveState === "conflict" ? (
                <TriangleAlert className="size-3 text-amber-600" aria-hidden />
              ) : null}
              {saveLabel}
            </span>
          ) : null}
          {onSkipReveal ? (
            <button
              type="button"
              onClick={onSkipReveal}
              className="inline-flex h-7 shrink-0 items-center rounded-md border border-border px-2.5 text-[11px] font-medium text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
            >
              {t("step4.report.stream.skip")}
            </button>
          ) : null}
          {editable ? (
            <button
              type="button"
              onClick={() => void persist()}
              disabled={!dirty || saving}
              title={t("step4.report.editor.saveHint")}
              className="inline-flex h-7 shrink-0 items-center gap-1.5 rounded-md bg-primary px-2.5 text-[11px] font-medium text-primary-foreground shadow-sm transition-colors hover:bg-primary/90 disabled:cursor-not-allowed disabled:opacity-40"
            >
              {saving ? (
                <Loader2 className="size-3 animate-spin" aria-hidden />
              ) : (
                <Save className="size-3" aria-hidden />
              )}
              {t("step4.report.editor.save")}
            </button>
          ) : null}
        </div>
      </div>

      {drift && (drift.missing_req_ids.length > 0 || drift.unknown_req_ids.length > 0) ? (
        <div
          role="status"
          className="mx-3 mt-2 flex items-start gap-2 rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs text-foreground"
        >
          <TriangleAlert className="mt-0.5 size-3.5 shrink-0 text-amber-600" aria-hidden />
          <div className="min-w-0 space-y-0.5">
            <p className="font-medium">{t("step4.report.editor.driftTitle")}</p>
            {drift.missing_req_ids.length > 0 ? (
              <p>{t("step4.report.editor.driftMissing", { ids: drift.missing_req_ids.join(", ") })}</p>
            ) : null}
            {drift.unknown_req_ids.length > 0 ? (
              <p>{t("step4.report.editor.driftUnknown", { ids: drift.unknown_req_ids.join(", ") })}</p>
            ) : null}
          </div>
        </div>
      ) : null}

      {report.openedVersion !== null && !report.conflict ? (
        <div className="mx-3 mt-2 flex flex-wrap items-center gap-2 rounded-lg border border-primary/30 bg-primary/5 px-3 py-2 text-xs text-foreground">
          <History className="size-3.5 shrink-0 text-primary" aria-hidden />
          <span className="min-w-0 flex-1">
            {t("step4.report.versions.openedBanner", {
              opened: report.openedVersion,
              current: report.version,
            })}
          </span>
          <button
            type="button"
            onClick={() => void report.openVersion(report.version)}
            className="rounded-md px-2 py-1 font-medium underline-offset-2 hover:underline"
          >
            {t("step4.report.versions.backToCurrent")}
          </button>
        </div>
      ) : null}

      {report.conflict ? (
        <div className="mx-3 mt-2 flex flex-wrap items-center gap-2 rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-xs text-amber-800 dark:text-amber-300">
          <TriangleAlert className="size-3.5 shrink-0" aria-hidden />
          <span className="min-w-0 flex-1">{t("step4.report.editor.conflict")}</span>
          <button
            type="button"
            onClick={() => report.acceptLatest()}
            className="inline-flex items-center gap-1 rounded-md border border-amber-500/40 px-2 py-1 font-medium hover:bg-amber-500/10"
          >
            <RefreshCw className="size-3" aria-hidden />
            {t("step4.report.editor.reload")}
          </button>
          <button
            type="button"
            onClick={() => void keepMine()}
            className="rounded-md px-2 py-1 font-medium underline-offset-2 hover:underline"
          >
            {t("step4.report.editor.keepMine")}
          </button>
        </div>
      ) : null}

      <div ref={contentRef} className="relative min-h-0 flex-1">
        {viewMode === "edit" ? (
          <div className="h-full min-h-0">
            <CodeMirrorEditor
              value={draft}
              readOnly={!editable}
              onChange={setDraft}
              onReqClick={handleReqClick}
              jumpTo={jumpTo}
            />
          </div>
        ) : (
          <div
            ref={previewRef}
            onScroll={onPreviewScroll}
            onClick={(e) => {
              if (!(e.target as HTMLElement).closest("[data-req-id], button, a")) {
                if (activeRequirementId) {
                  setActiveRequirementId(null);
                  focusGraph([]);
                }
              }
            }}
            className="h-full min-h-0 overflow-y-auto px-5 py-4"
          >
            <div className="mx-auto max-w-3xl space-y-2">
              {chunks.map((chunk, index) => {
                const Renderer =
                  isLive && index === chunks.length - 1 ? SrsStreamingMarkdown : SrsMarkdown;
                return (
                  <Renderer
                    key={chunk.key}
                    markdown={chunk.markdown}
                    sections={sections}
                    activeReqId={activeRequirementId}
                    onReqClick={handleReqClick}
                  />
                );
              })}
              {waiting ? (
                <SrsWritingIndicator steps={report.writerSteps} hasText={target.trim().length > 0} />
              ) : isLive ? (
                <span
                  className="ml-0.5 inline-block h-4 w-1.5 animate-pulse rounded-sm bg-primary align-text-bottom"
                  aria-hidden
                />
              ) : null}
            </div>
          </div>
        )}

        {isLive && !stuck ? (
          <button
            type="button"
            onClick={() => {
              const node = previewRef.current;
              if (node) node.scrollTop = node.scrollHeight;
              stuckRef.current = true;
              setStuck(true);
            }}
            className="absolute bottom-3 left-1/2 z-10 inline-flex -translate-x-1/2 items-center gap-1.5 rounded-full border border-border bg-card px-3 py-1.5 text-xs font-medium shadow-lg ring-1 ring-foreground/10 hover:bg-muted"
          >
            <ArrowDown className="size-3.5" aria-hidden />
            {t("step4.report.stream.scrollToBottom")}
          </button>
        ) : null}
      </div>

      <SelectionFloatingToolbar
        container={contentRef}
        onAction={handleSelectionAction}
        disabled={!doc && !isLive}
      />
    </div>
  );
}
