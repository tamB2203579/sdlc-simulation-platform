"use client";

/**
 * Design models panel — the diagram view inside the report pane.
 *
 * Lists the report's diagrams, generates new ones (each request adds one), deletes them, previews them
 * client-side, and embeds Draw.io for drag-and-drop editing. Saving in Draw.io exports the XML
 * + SVG and persists them via PUT so the export and later opens keep the edited drawing.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Loader2,
  Workflow,
  Eye,
  PencilRuler,
  Save,
  Trash2,
  ChevronRight,
  ZoomIn,
  ZoomOut,
  Maximize2,
} from "lucide-react";

import {
  deleteDiagram,
  diagramTaskStatus,
  generateDiagram,
  listDiagrams,
  updateDiagram,
  type Diagram,
  type DiagramType,
} from "@/api/report";
import type {
  DesignModelsMode,
  DesignModelsPanelProps,
  DrawioEditorProps,
  EmptyHintProps,
  MermaidPreviewProps,
  PanelShellProps,
  ZoomPanProps,
} from "@/components/step4/types";
import { DRAWIO_EMBED_URL, DRAWIO_ORIGIN, PLANTUML_URL } from "@/lib/constants";
import { decodeDrawioSvg } from "@/lib/report/drawio-export";
import { useSrsSync } from "@/components/step4/srs-sync-context";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

const DIAGRAM_TYPES: DiagramType[] = [
  "use_case",
  "architecture",
  "sequence",
  "class",
  "activity",
  "state",
  "component",
  "deployment",
  "er",
];
const DIAGRAM_GENERATION_WAIT_MS = 5 * 60_000;
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

/** A diagram's title, numbered when several diagrams share it. */
function diagramLabel(diagram: Diagram, diagrams: Diagram[]): string {
  const same = diagrams.filter((d) => d.title === diagram.title);
  return same.length > 1 ? `${diagram.title} (${same.indexOf(diagram) + 1})` : diagram.title;
}

export function DesignModelsPanel({ reportId, className }: DesignModelsPanelProps) {
  const { t } = useT();
  const { diagramsRefresh } = useSrsSync();
  const [diagrams, setDiagrams] = useState<Diagram[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [mode, setMode] = useState<DesignModelsMode>("preview");
  const [loading, setLoading] = useState(false);
  const [busyType, setBusyType] = useState<DiagramType | null>(null);
  const [saving, setSaving] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const mountedRef = useRef(true);
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const selected = diagrams.find((d) => d.diagram_id === selectedId) ?? null;

  const load = useCallback(async (preferId?: string | null) => {
    if (!reportId) return;
    setLoading(true);
    try {
      const list = await listDiagrams(reportId);
      if (!mountedRef.current) return;
      setDiagrams(list);
      // A selection that no longer exists falls back to the first diagram.
      setSelectedId((cur) => {
        const has = (id: string | null | undefined): id is string =>
          !!id && list.some((d) => d.diagram_id === id);
        if (has(preferId)) return preferId;
        return has(cur) ? cur : (list[0]?.diagram_id ?? null);
      });
      setError(null);
    } catch {
      if (mountedRef.current) setDiagrams([]);
    } finally {
      if (mountedRef.current) setLoading(false);
    }
  }, [reportId]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- load fetches the diagrams and shows its spinner.
    void load();
  }, [load]);

  // The report agent saved a diagram: reload and show it.
  useEffect(() => {
    if (diagramsRefresh.nonce === 0) return;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- reacts to a save made by the agent in another pane.
    void load(diagramsRefresh.diagramId);
    setMode("preview");
  }, [diagramsRefresh, load]);

  const handleGenerate = useCallback(
    async (type: DiagramType) => {
      if (!reportId) return;
      setBusyType(type);
      setError(null);
      try {
        const { task_id } = await generateDiagram(reportId, type);
        const deadline = Date.now() + DIAGRAM_GENERATION_WAIT_MS;
        while (Date.now() < deadline) {
          if (!mountedRef.current) return;
          const task = await diagramTaskStatus(reportId, task_id);
          if (task.status === "completed") {
            const list = await listDiagrams(reportId);
            if (!mountedRef.current) return;
            setDiagrams(list);
            setSelectedId(task.result?.diagram_id ?? list.filter((d) => d.type === type).at(-1)?.diagram_id ?? null);
            setMode("preview");
            return;
          }
          if (task.status === "failed") {
            setError(task.error || t("step4.diagrams.genFailed"));
            return;
          }
          await sleep(1200);
        }
        if (mountedRef.current) setError(t("step4.diagrams.genStillRunning"));
      } catch (err) {
        if (mountedRef.current) setError(err instanceof Error ? err.message : t("step4.diagrams.genFailed"));
      } finally {
        if (mountedRef.current) setBusyType(null);
      }
    },
    [reportId, t],
  );

  const handleDelete = useCallback(
    async (diagram: Diagram, label: string) => {
      if (!reportId || !window.confirm(t("step4.diagrams.deleteConfirm", { title: label }))) return;
      setDeleting(true);
      setError(null);
      try {
        await deleteDiagram(reportId, diagram.diagram_id);
        if (mountedRef.current) await load();
      } catch (err) {
        if (mountedRef.current) setError(err instanceof Error ? err.message : t("step4.diagrams.deleteFailed"));
      } finally {
        if (mountedRef.current) setDeleting(false);
      }
    },
    [load, reportId, t],
  );

  if (!reportId) {
    return (
      <PanelShell className={className}>
        <EmptyHint icon={<Workflow className="size-5" />} text={t("step4.diagrams.noReport")} />
      </PanelShell>
    );
  }

  return (
    <PanelShell className={className}>
      {/* Toolbar: type generators + preview/edit switch */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border/70 px-3 py-2">
        <div className="flex flex-wrap items-center gap-1.5">
          {DIAGRAM_TYPES.map((type) => {
            const busy = busyType === type;
            return (
              <button
                key={type}
                type="button"
                onClick={() => handleGenerate(type)}
                disabled={!!busyType}
                className={cn(
                  "inline-flex cursor-pointer items-center gap-1.5 rounded-lg border px-2.5 py-1 font-mono text-[11px] font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-60",
                  "border-primary/30 bg-primary/5 text-primary hover:bg-primary/10",
                )}
                title={t("step4.diagrams.generate")}
              >
                {busy ? <Loader2 className="size-3 animate-spin" /> : <Workflow className="size-3" />}
                {t(`step4.diagrams.type.${type}`)}
              </button>
            );
          })}
        </div>
        {selected && (
          <div className="flex items-center gap-1.5">
            <div role="tablist" className="flex items-center gap-0.5 rounded-lg border border-border bg-muted/60 p-0.5">
              {(["preview", "edit"] as DesignModelsMode[]).map((m) => (
                <button
                  key={m}
                  type="button"
                  role="tab"
                  aria-selected={mode === m}
                  onClick={() => {
                    setMode(m);
                    setError(null);
                  }}
                  className={cn(
                    "inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium transition-all active:scale-95",
                    mode === m ? "bg-card text-foreground shadow-sm ring-1 ring-foreground/10" : "text-muted-foreground hover:text-foreground",
                  )}
                >
                  {m === "preview" ? <Eye className="size-3.5" /> : <PencilRuler className="size-3.5" />}
                  {t(`step4.diagrams.mode.${m}`)}
                </button>
              ))}
            </div>
            <button
              type="button"
              onClick={() => handleDelete(selected, diagramLabel(selected, diagrams))}
              disabled={deleting || saving}
              aria-label={t("step4.diagrams.delete")}
              title={t("step4.diagrams.delete")}
              className="inline-flex size-7 cursor-pointer items-center justify-center rounded-md border border-border text-muted-foreground transition-colors hover:border-destructive/40 hover:text-destructive disabled:cursor-not-allowed disabled:opacity-60"
            >
              {deleting ? <Loader2 className="size-3.5 animate-spin" /> : <Trash2 className="size-3.5" aria-hidden />}
            </button>
          </div>
        )}
      </div>

      {diagrams.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5 border-b border-border/70 px-3 py-2">
          {diagrams.map((d) => (
            <button
              key={d.diagram_id}
              type="button"
              onClick={() => {
                setSelectedId(d.diagram_id);
                setError(null);
              }}
              className={cn(
                "rounded-full border px-2.5 py-0.5 text-[11px] font-medium transition-colors",
                d.diagram_id === selectedId
                  ? "border-primary/40 bg-primary/10 text-primary"
                  : "border-border text-muted-foreground hover:text-foreground",
              )}
            >
              {diagramLabel(d, diagrams)}
            </button>
          ))}
        </div>
      )}

      {error && <p className="px-3 py-2 text-xs text-destructive">{error}</p>}

      <div className="min-h-0 flex-1 overflow-hidden p-3">
        {loading && diagrams.length === 0 ? (
          <EmptyHint icon={<Loader2 className="size-5 animate-spin" />} text={t("step4.diagrams.loading")} />
        ) : !selected ? (
          <EmptyHint icon={<Workflow className="size-5" />} text={t("step4.diagrams.empty")} />
        ) : mode === "preview" ? (
          <MermaidPreview diagram={selected} t={t} />
        ) : (
          <DrawioEditor
            key={selected.diagram_id}
            diagram={selected}
            reportId={reportId}
            saving={saving}
            setSaving={setSaving}
            onSaved={load}
            onError={setError}
            t={t}
          />
        )}
      </div>
    </PanelShell>
  );
}

function PanelShell({ children, className }: PanelShellProps) {
  return <div className={cn("flex min-h-0 flex-1 flex-col overflow-hidden", className)}>{children}</div>;
}

/** Scrollable zoom + drag-pan frame for a diagram (buttons, ctrl/wheel zoom, drag to pan). */
function ZoomPan({ children, className }: ZoomPanProps) {
  const { t } = useT();
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const drag = useRef<{ x: number; y: number; px: number; py: number } | null>(null);
  const [dragging, setDragging] = useState(false);
  const frameRef = useRef<HTMLDivElement>(null);
  const clamp = (z: number) => Math.min(4, Math.max(0.2, z));

  useEffect(() => {
    const el = frameRef.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      setZoom((z) => clamp(z * (e.deltaY < 0 ? 1.12 : 0.89)));
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, []);

  return (
    <div
      ref={frameRef}
      className={cn("relative overflow-hidden rounded-xl border border-border/80 bg-white dark:bg-muted/20", className)}
      onPointerDown={(e) => {
        drag.current = { x: e.clientX, y: e.clientY, px: pan.x, py: pan.y };
        e.currentTarget.setPointerCapture(e.pointerId);
        setDragging(true);
      }}
      onPointerMove={(e) => {
        if (!drag.current) return;
        setPan({ x: drag.current.px + (e.clientX - drag.current.x), y: drag.current.py + (e.clientY - drag.current.y) });
      }}
      onPointerUp={() => {
        drag.current = null;
        setDragging(false);
      }}
      style={{ cursor: dragging ? "grabbing" : "grab" }}
    >
      <div
        className="origin-top-left p-4"
        style={{ transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom})` }}
      >
        {children}
      </div>
      {/* The frame captures the pointer to pan; a captured press would never reach these buttons as a click. */}
      <div className="absolute right-2 top-2 flex flex-col gap-1" onPointerDown={(e) => e.stopPropagation()}>
        {[
          { Icon: ZoomIn, label: t("step4.diagrams.zoomIn"), fn: () => setZoom((z) => clamp(z * 1.2)) },
          { Icon: ZoomOut, label: t("step4.diagrams.zoomOut"), fn: () => setZoom((z) => clamp(z / 1.2)) },
          { Icon: Maximize2, label: t("step4.diagrams.zoomReset"), fn: () => { setZoom(1); setPan({ x: 0, y: 0 }); } },
        ].map(({ Icon, label, fn }) => (
          <button
            key={label}
            type="button"
            onClick={fn}
            aria-label={label}
            title={label}
            className="inline-flex size-7 cursor-pointer items-center justify-center rounded-md border border-border bg-card/90 text-muted-foreground shadow-sm hover:text-foreground"
          >
            <Icon className="size-3.5" aria-hidden />
          </button>
        ))}
      </div>
    </div>
  );
}

function EmptyHint({ icon, text }: EmptyHintProps) {
  return (
    <div className="flex h-full flex-col items-center justify-center gap-3 rounded-xl border border-dashed border-border/80 bg-muted/20 px-6 text-center text-muted-foreground">
      <span className="flex size-11 items-center justify-center rounded-full border border-border bg-background">{icon}</span>
      <p className="max-w-xs text-xs leading-relaxed">{text}</p>
    </div>
  );
}

/**
 * Renders a diagram: the drawing saved from Draw.io when there is one, since it holds the user's edits;
 * else PlantUML (use-case, real UML) via the PlantUML server, else Mermaid client-side.
 */
function MermaidPreview({ diagram, t }: MermaidPreviewProps) {
  const isPlantuml = diagram.format === "plantuml";
  const [svg, setSvg] = useState<string>("");
  const [failed, setFailed] = useState(false);
  const [showList, setShowList] = useState(false);
  const [plantumlUrl, setPlantumlUrl] = useState<string>("");
  // The saved SVG comes from the API, so it is shown as an image, where its scripts cannot run.
  const savedSvgUrl = useMemo(
    () =>
      diagram.drawio_xml && diagram.svg
        ? `data:image/svg+xml;charset=utf-8,${encodeURIComponent(diagram.svg)}`
        : "",
    [diagram.drawio_xml, diagram.svg],
  );

  useEffect(() => {
    let active = true;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- clears the previous render before this diagram is drawn.
    setFailed(false);
    setSvg("");
    setPlantumlUrl("");
    if (savedSvgUrl) return;
    if (isPlantuml) {
      (async () => {
        try {
          const encoder = (await import("plantuml-encoder")).default;
          if (active) setPlantumlUrl(`${PLANTUML_URL}/svg/${encoder.encode(diagram.mermaid)}`);
        } catch {
          if (active) setFailed(true);
        }
      })();
      return () => {
        active = false;
      };
    }
    (async () => {
      try {
        const mermaid = (await import("mermaid")).default;
        mermaid.initialize({ startOnLoad: false, theme: "neutral", securityLevel: "strict" });
        // Validate first so invalid Mermaid shows the source cleanly instead of Mermaid's error graphic.
        const ok = await mermaid.parse(diagram.mermaid, { suppressErrors: true });
        if (!ok) {
          if (active) setFailed(true);
          return;
        }
        const { svg } = await mermaid.render(`mmd-${diagram.diagram_id}-${Date.now()}`, diagram.mermaid);
        if (active) setSvg(svg);
      } catch {
        if (active) setFailed(true);
      }
    })();
    return () => {
      active = false;
    };
  }, [diagram.diagram_id, diagram.mermaid, isPlantuml, savedSvgUrl]);

  const imageUrl = savedSvgUrl || (isPlantuml ? plantumlUrl : "");
  const ready = !!imageUrl || (!isPlantuml && !!svg);
  return (
    <div className="flex h-full flex-col gap-2">
      {failed ? (
        <div className="min-h-0 flex-1 overflow-auto rounded-xl border border-border/80 bg-white p-4 dark:bg-muted/20">
          <pre className="whitespace-pre-wrap font-mono text-[11px] text-muted-foreground">{diagram.mermaid}</pre>
        </div>
      ) : !ready ? (
        <div className="flex min-h-0 flex-1 items-center justify-center rounded-xl border border-border/80 bg-white text-muted-foreground dark:bg-muted/20">
          <Loader2 className="size-5 animate-spin" />
        </div>
      ) : (
        <ZoomPan className="min-h-0 flex-1">
          {imageUrl ? (
            // eslint-disable-next-line @next/next/no-img-element -- a PlantUML server URL or an SVG data URL, which next/image cannot optimize.
            <img src={imageUrl} alt={diagram.title} className="max-w-none select-none" draggable={false} onError={() => setFailed(true)} />
          ) : (
            <div className="[&_svg]:h-auto [&_svg]:max-w-none" dangerouslySetInnerHTML={{ __html: svg }} />
          )}
        </ZoomPan>
      )}
      {diagram.linked_req_ids.length > 0 && (
        <div className="shrink-0 font-mono text-[11px] text-muted-foreground">
          <button
            type="button"
            onClick={() => setShowList((v) => !v)}
            className="inline-flex cursor-pointer items-center gap-1 hover:text-foreground"
          >
            <ChevronRight className={cn("size-3 transition-transform", showList && "rotate-90")} aria-hidden />
            {t("step4.diagrams.coversCount", { n: diagram.linked_req_ids.length })}
          </button>
          {showList && (
            <p className="mt-1 leading-relaxed break-words">{diagram.linked_req_ids.join(", ")}</p>
          )}
        </div>
      )}
    </div>
  );
}

/** Embeds Draw.io; opens the saved drawing or converts the source to shapes, and on Save exports XML+SVG back to the backend. */
function DrawioEditor({
  diagram,
  reportId,
  saving,
  setSaving,
  onSaved,
  onError,
  t,
}: DrawioEditorProps) {
  const frameRef = useRef<HTMLIFrameElement>(null);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    function onMessage(evt: MessageEvent) {
      if (
        typeof evt.data !== "string" ||
        evt.origin !== DRAWIO_ORIGIN ||
        !frameRef.current ||
        evt.source !== frameRef.current.contentWindow
      )
        return;
      let msg: { event?: string; xml?: string; data?: string; error?: unknown };
      try {
        msg = JSON.parse(evt.data);
      } catch {
        return;
      }
      if (msg.event === "init") {
        frameRef.current.contentWindow?.postMessage(
          JSON.stringify(
            diagram.drawio_xml
              ? { action: "load", autosave: 0, xml: diagram.drawio_xml }
              : { action: "load", autosave: 0, descriptor: { format: diagram.format ?? "mermaid", data: diagram.mermaid } },
          ),
          DRAWIO_ORIGIN,
        );
      } else if (msg.event === "load") {
        if (msg.error) onError(t("step4.diagrams.drawioLoadFailed"));
        else setReady(true);
      } else if (msg.event === "export") {
        if (!msg.xml) {
          onError(t("step4.diagrams.saveFailed"));
          setSaving(false);
          return;
        }
        // The saved PNG shows the old drawing; the next export makes a new one.
        void updateDiagram(reportId, diagram.diagram_id, { drawio_xml: msg.xml, svg: decodeDrawioSvg(msg.data), png: "" })
          .then(() => onSaved())
          .catch((err) => onError(err instanceof Error ? err.message : t("step4.diagrams.saveFailed")))
          .finally(() => setSaving(false));
      }
    }
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, [diagram.diagram_id, diagram.drawio_xml, diagram.format, diagram.mermaid, reportId, onSaved, onError, setSaving, t]);

  const handleSave = () => {
    setSaving(true);
    frameRef.current?.contentWindow?.postMessage(JSON.stringify({ action: "export", format: "xmlsvg" }), DRAWIO_ORIGIN);
  };

  return (
    <div className="flex h-full flex-col gap-2">
      <div className="min-h-0 flex-1 overflow-hidden rounded-xl border border-border/80">
        <iframe ref={frameRef} src={DRAWIO_EMBED_URL} title="Draw.io" className="size-full border-0" />
      </div>
      <div className="flex shrink-0 items-center justify-end">
        <button
          type="button"
          onClick={handleSave}
          disabled={saving || !ready}
          className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg bg-gradient-brand px-3 py-1.5 text-xs font-semibold text-primary-foreground disabled:cursor-not-allowed disabled:opacity-60"
        >
          {saving ? <Loader2 className="size-3.5 animate-spin" /> : <Save className="size-3.5" />}
          {t("step4.diagrams.save")}
        </button>
      </div>
    </div>
  );
}
