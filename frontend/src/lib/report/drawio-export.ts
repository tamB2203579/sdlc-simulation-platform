/**
 * Converts a report's diagrams with the Draw.io embed and saves the files on the report.
 *
 * This runs before a Draw.io or bundle export because only a real browser can do it: the embed
 * host refuses headless Chromium, so the backend cannot convert diagrams while it builds a file.
 */

import { listDiagrams, updateDiagram, type Diagram } from "@/api/report";
import { DRAWIO_EMBED_URL, DRAWIO_ORIGIN } from "@/lib/constants";

const STEP_TIMEOUT_MS = 30_000;
const SVG_DATA_PREFIX = "data:image/svg+xml;base64,";

interface DrawioMessage {
  event?: string;
  xml?: string;
  data?: string;
  error?: unknown;
}

export interface DiagramFilesResult {
  total: number;
  /** Titles of the diagrams Draw.io could not convert. */
  failed: string[];
}

/** The SVG markup inside an export reply from Draw.io, or an empty string. */
export function decodeDrawioSvg(data: string | undefined): string {
  if (!data?.startsWith(SVG_DATA_PREFIX)) return "";
  const bytes = Uint8Array.from(atob(data.slice(SVG_DATA_PREFIX.length)), (c) => c.charCodeAt(0));
  return new TextDecoder().decode(bytes);
}

function nextMessage(frame: HTMLIFrameElement, event: string): Promise<DrawioMessage> {
  return new Promise((resolve, reject) => {
    const finish = (settle: () => void) => {
      clearTimeout(timer);
      window.removeEventListener("message", onMessage);
      settle();
    };
    const timer = setTimeout(() => finish(() => reject(new Error(`Draw.io sent no ${event} reply`))), STEP_TIMEOUT_MS);
    function onMessage(evt: MessageEvent) {
      if (evt.origin !== DRAWIO_ORIGIN || evt.source !== frame.contentWindow || typeof evt.data !== "string") return;
      let msg: DrawioMessage;
      try {
        msg = JSON.parse(evt.data);
      } catch {
        return;
      }
      if (msg.event === event) finish(() => resolve(msg));
    }
    window.addEventListener("message", onMessage);
  });
}

function ask(frame: HTMLIFrameElement, event: string, action: Record<string, unknown>): Promise<DrawioMessage> {
  const reply = nextMessage(frame, event);
  frame.contentWindow?.postMessage(JSON.stringify(action), DRAWIO_ORIGIN);
  return reply;
}

async function convert(frame: HTMLIFrameElement, diagram: Diagram) {
  const loaded = await ask(frame, "load", {
    action: "load",
    autosave: 0,
    // A saved drawing holds the user's edits, so it wins over the generated source.
    ...(diagram.drawio_xml
      ? { xml: diagram.drawio_xml }
      : { descriptor: { format: diagram.format ?? "mermaid", data: diagram.mermaid } }),
  });
  if (loaded.error || !(diagram.drawio_xml || loaded.xml)) throw new Error("Draw.io could not load the diagram");

  const svg = decodeDrawioSvg((await ask(frame, "export", { action: "export", format: "xmlsvg" })).data);
  const png = (await ask(frame, "export", { action: "export", format: "png", scale: 2, border: 10 })).data;
  if (!svg || !png) throw new Error("Draw.io could not export the diagram");
  return { drawio_xml: diagram.drawio_xml || loaded.xml, svg: diagram.svg || svg, png };
}

/** Create and save the missing Draw.io, SVG and PNG files of every diagram in a report. */
export async function prepareDiagramFiles(reportId: string): Promise<DiagramFilesResult> {
  const diagrams = await listDiagrams(reportId);
  const pending = diagrams.filter((d) => !d.drawio_xml || !d.svg || !d.png);
  const failed: string[] = [];
  if (pending.length === 0) return { total: diagrams.length, failed };

  const frame = document.createElement("iframe");
  frame.src = DRAWIO_EMBED_URL;
  frame.title = "Draw.io";
  frame.setAttribute("aria-hidden", "true");
  frame.style.cssText = "position:fixed;left:-10000px;top:0;width:1200px;height:800px;border:0";
  try {
    const ready = nextMessage(frame, "init");
    document.body.appendChild(frame);
    await ready;
    for (const diagram of pending) {
      try {
        await updateDiagram(reportId, diagram.diagram_id, await convert(frame, diagram));
      } catch {
        failed.push(diagram.title);
      }
    }
  } catch {
    return { total: diagrams.length, failed: pending.map((d) => d.title) };
  } finally {
    frame.remove();
  }
  return { total: diagrams.length, failed };
}
