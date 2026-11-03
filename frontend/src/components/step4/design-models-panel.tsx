"use client";

/**
 * Design models panel — the diagram view inside the Step 4 report pane.
 *
 * Lists the report's diagrams, generates/redraws them (backend Mermaid engine), previews the
 * Mermaid client-side, and embeds Draw.io for drag-and-drop editing. Saving in Draw.io exports the XML
 * + SVG and persists them via PUT so the export and later opens keep the edited drawing.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import {
  Loader2,
  RefreshCw,
  Workflow,
  Eye,
  PencilRuler,
  Save,
  ChevronRight,
  ZoomIn,
  ZoomOut,
  Maximize2,
} from "lucide-react";

import {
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
import { PLANTUML_URL } from "@/lib/constants";
import { useSrsSync } from "@/components/step4/srs-sync-context";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

const DIAGRAM_TYPES: DiagramType[] = ["use_case", "architecture", "sequence"];
const DRAWIO_SRC =
  "https://embed.diagrams.net/?embed=1&proto=json&spin=1&ui=min&noSaveBtn=1&noExitBtn=1&libraries=0";
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

export function DesignModelsPanel({ reportId, className }: DesignModelsPanelProps) {
  const { t } = useT();
  const { diagramsRefresh } = useSrsSync();
  const [diagrams, setDiagrams] = useState<Diagram[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [mode, setMode] = useState<DesignModelsMode>("preview");
  const [loading, setLoading] = useState(false);
  const [busyType, setBusyType] = useState<DiagramType | null>(null);
  const [saving, setSaving] = useState(false);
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
      // A regenerated diagram gets a new id, so a stale selection falls back.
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
        for (let i = 0; i < 60; i++) {
          if (!mountedRef.current) return;
          const task = await diagramTaskStatus(reportId, task_id);
          if (task.status === "completed") {
            const list = await listDiagrams(reportId);
            if (!mountedRef.current) return;
            setDiagrams(list);
            setSelectedId(task.result?.diagram_id ?? list.find((d) => d.type === type)?.diagram_id ?? null);
            setMode("preview");
            break;
          }
          if (task.status === "failed") {
            setError(task.error || t("step4.diagrams.genFailed"));
            break;
          }
          await sleep(1200);
        }
      } catch (err) {
        if (mountedRef.current) setError(err instanceof Error ? err.message : t("step4.diagrams.genFailed"));
      } finally {
        if (mountedRef.current) setBusyType(null);
      }
    },
    [reportId, t],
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
            const exists = diagrams.some((d) => d.type === type);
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
                title={exists ? t("step4.diagrams.redraw") : t("step4.diagrams.generate")}
              >
                {busy ? <Loader2 className="size-3 animate-spin" /> : exists ? <RefreshCw className="size-3" /> : <Workflow className="size-3" />}
                {t(`step4.diagrams.type.${type}`)}
              </button>
            );
          })}
        </div>
        {selected && (
          <div role="tablist" className="flex items-center gap-0.5 rounded-lg border border-border bg-muted/60 p-0.5">
            {(["preview", "edit"] as DesignModelsMode[]).map((m) => (
              <button
                key={m}
                type="button"
                role="tab"
                aria-selected={mode === m}
                onClick={() => setMode(m)}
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
        )}
      </div>

      {/* Diagram selector chips */}
      {diagrams.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5 border-b border-border/70 px-3 py-2">
          {diagrams.map((d) => (
            <button
              key={d.diagram_id}
              type="button"
              onClick={() => setSelectedId(d.diagram_id)}
              className={cn(
                "rounded-full border px-2.5 py-0.5 text-[11px] font-medium transition-colors",
                d.diagram_id === selectedId
                  ? "border-primary/40 bg-primary/10 text-primary"
                  : "border-border text-muted-foreground hover:text-foreground",
              )}
            >
              {d.title}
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
            diagram={selected}
            reportId={reportId}
            saving={saving}
            setSaving={setSaving}
            onSaved={load}
            saveLabel={t("step4.diagrams.save")}
          />
        )}
      </div>
    </PanelShell>
  );
}

/* ----------------------------- subcomponents ----------------------------- */

function PanelShell({ children, className }: PanelShellProps) {
  return <div className={cn("flex min-h-0 flex-1 flex-col overflow-hidden", className)}>{children}</div>;
}

/** Scrollable zoom + drag-pan frame for a diagram (buttons, ctrl/wheel zoom, drag to pan). */
function ZoomPan({ children, className }: ZoomPanProps) {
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
      <div className="absolute right-2 top-2 flex flex-col gap-1">
        {[
          { Icon: ZoomIn, fn: () => setZoom((z) => clamp(z * 1.2)) },
          { Icon: ZoomOut, fn: () => setZoom((z) => clamp(z / 1.2)) },
          { Icon: Maximize2, fn: () => { setZoom(1); setPan({ x: 0, y: 0 }); } },
        ].map(({ Icon, fn }, i) => (
          <button
            key={i}
            type="button"
            onClick={fn}
            className="inline-flex size-7 items-center justify-center rounded-md border border-border bg-card/90 text-muted-foreground shadow-sm hover:text-foreground"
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

/** Renders a diagram: PlantUML (use-case, real UML) via the PlantUML server, else Mermaid client-side. */
function MermaidPreview({ diagram, t }: MermaidPreviewProps) {
  const isPlantuml = diagram.format === "plantuml";
  const [svg, setSvg] = useState<string>("");
  const [failed, setFailed] = useState(false);
  const [showList, setShowList] = useState(false);
  const [plantumlUrl, setPlantumlUrl] = useState<string>("");

  useEffect(() => {
    let active = true;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- clears the previous render before this diagram is drawn.
    setFailed(false);
    setSvg("");
    setPlantumlUrl("");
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
  }, [diagram.diagram_id, diagram.mermaid, isPlantuml]);

  const ready = isPlantuml ? !!plantumlUrl : !!svg;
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
          {isPlantuml ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={plantumlUrl} alt={diagram.title} className="max-w-none select-none" draggable={false} onError={() => setFailed(true)} />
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

/** Embeds Draw.io; loads saved XML, and on Save exports XML+SVG back to the backend. */
function DrawioEditor({
  diagram,
  reportId,
  saving,
  setSaving,
  onSaved,
  saveLabel,
}: DrawioEditorProps) {
  const frameRef = useRef<HTMLIFrameElement>(null);

  useEffect(() => {
    function onMessage(evt: MessageEvent) {
      if (typeof evt.data !== "string" || !frameRef.current || evt.source !== frameRef.current.contentWindow) return;
      let msg: { event?: string; xml?: string; data?: string };
      try {
        msg = JSON.parse(evt.data);
      } catch {
        return;
      }
      if (msg.event === "init") {
        frameRef.current.contentWindow?.postMessage(
          JSON.stringify({ action: "load", autosave: 0, xml: diagram.drawio_xml || "" }),
          "*",
        );
      } else if (msg.event === "export" && msg.xml) {
        const svg = msg.data?.startsWith("data:image/svg+xml;base64,")
          ? decodeURIComponent(escape(atob(msg.data.split(",", 2)[1])))
          : "";
        void updateDiagram(reportId, diagram.diagram_id, { drawio_xml: msg.xml, svg })
          .then(() => onSaved())
          .finally(() => setSaving(false));
      }
    }
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, [diagram.diagram_id, diagram.drawio_xml, reportId, onSaved, setSaving]);

  const handleSave = () => {
    setSaving(true);
    frameRef.current?.contentWindow?.postMessage(JSON.stringify({ action: "export", format: "xmlsvg" }), "*");
  };

  return (
    <div className="flex h-full flex-col gap-2">
      <div className="min-h-0 flex-1 overflow-hidden rounded-xl border border-border/80">
        <iframe ref={frameRef} src={DRAWIO_SRC} title="Draw.io" className="size-full border-0" />
      </div>
      <div className="flex shrink-0 items-center justify-end">
        <button
          type="button"
          onClick={handleSave}
          disabled={saving}
          className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg bg-gradient-brand px-3 py-1.5 text-xs font-semibold text-primary-foreground disabled:cursor-not-allowed disabled:opacity-60"
        >
          {saving ? <Loader2 className="size-3.5 animate-spin" /> : <Save className="size-3.5" />}
          {saveLabel}
        </button>
      </div>
    </div>
  );
}
